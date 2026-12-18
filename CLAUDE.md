# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

Django web app that publishes the weekly class schedules (horarios) of the careers of the
Facultad de Ciencias Físico Matemáticas y Naturales (FCFMyN), Universidad Nacional de San Luis.
Anonymous users browse schedules; logged-in staff edit them through a custom panel (`/panel/`).

The domain, code identifiers, UI strings, templates and commit history are in **Spanish**
(Rioplatense voice: "tenés", "podés", "dejá"). Keep new user-facing text and identifiers in
Spanish and in that voice. `ano` means *año* (year of the degree); `cuatrimestre` is the semester.

## Stack

- Python 3, Django ≥ 6, single app `horarios`, project package `config`
- PostgreSQL via `dj-database-url` (`DATABASE_URL`); settings via `python-decouple` reading `.env`
- Server-rendered templates + Bootstrap 5.3 / Bootstrap Icons **from CDN** (no JS build step);
  the only local static file is `horarios/static/horarios/css/custom.css`
- `openpyxl` (Excel export), `xhtml2pdf` (PDF export), `whitenoise` + `gunicorn` for deployment on Render

## Commands

Windows dev machine; the venv lives in `venv/` (gitignored).

```bash
venv\Scripts\activate                 # PowerShell: venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate              # also creates groups + seeds careers (data migrations)
python manage.py createsuperuser
python manage.py runserver
python manage.py makemigrations horarios
# Tests: override DATABASE_URL with SQLite so they never touch the DB in .env
# (env vars take precedence over .env in python-decouple)
DATABASE_URL=sqlite:///<scratch-dir>/test.db python manage.py test horarios
python manage.py collectstatic        # → staticfiles/ (served by whitenoise)

# Data commands (horarios/management/commands/)
python manage.py actualizar_carreras              # upsert careers by código, delete C01–C22 placeholders
python manage.py importar_materias                # scrape planesestudio.unsl.edu.ar for all careers
python manage.py importar_materias --carrera 03062
python manage.py importar_materias --limpiar      # DELETE existing materias first (cascades to horarios!)
python manage.py importar_materias --carrera 03062 --plan 28/12   # needed once a carrera has 2+ plans
python manage.py importar_materias --carrera 03025 --plan 13/08 --url "<page of that plan>" --dry-run -v 2
#   --url imports any plan page from planesestudio.unsl.edu.ar; --plan is created if it doesn't exist.
#   Names go through formatear_nombre ("ALGEBRA II" → "Algebra II", "de/y/la" lowercase).
#   Materias imported before that fix have names like "Algebra Ii".
python manage.py plantilla_docentes plantilla_docentes.xlsx  # template listing every materia (read-only)
python manage.py importar_docentes docentes.xlsx --dry-run   # preview; always run this first
python manage.py importar_docentes docentes.xlsx [--hoja H] [--creado-por USER]
python manage.py importar_directores directores.xlsx [--dry-run] [--creado-por USER]  # .xlsx or .csv
```

`importar_directores` reads Carrera (code or full name) / Nombre / Apellido (optional) / Email.
It creates accounts with username = email = initial password, adds them to the `director` group
and creates `DirectorCarrera` rows. Academic titles (Dr., Mg., Ing.) are stripped from the names.
Existing accounts get the role added and keep their password. The career directors were loaded
into production on 2026-12-17 from a local, gitignored `directores.xlsx` that maps each director to a career code.

`importar_docentes` reads an Excel with the columns Carrera / Materia / Docente / Correo
(the header row is found automatically, and matching ignores case and accents). It also reads
the optional columns `ID materia`, an exact match emitted by `plantilla_docentes`, and `Año`,
which separates materias that share a name such as "Optativa". Rows with no docente and no
correo are skipped. `*.xlsx` is gitignored because these sheets hold personal emails. It creates
`editor` accounts with username = email = initial password, adds `MateriaAsignacion` rows and
sets `Materia.docente`. Existing accounts keep their password. Rows it cannot match are
reported and skipped.

Forced password change: the `user_logged_in` receiver in `horarios/middleware.py` sets a session
flag when the password equals the email. While that flag is set, `ForzarCambioPasswordMiddleware`
sends every request to `password_change` (`/accounts/password/`, `CambiarPasswordView`).

`importar_materias` makes live HTTP requests (0.5 s pause between careers) and uses
`get_or_create` keyed on `(carrera, codigo)`, so re-running it does not update existing rows.

## Configuration

`config/settings.py` reads from `.env` (template: `.env.example`):

- `DATABASE_URL` — **required**, no default; Django will not start without it.
  The README's `DB_NAME/DB_USER/...` variables are obsolete (that block is commented out in settings).
- `SECRET_KEY`, `DEBUG` (default `True`), `ALLOWED_HOSTS` (default includes `.onrender.com`).
- `CSRF_TRUSTED_ORIGINS` is hardcoded to `https://*.onrender.com`.
- Locale `es-ar`, TZ `America/Argentina/Buenos_Aires`. Login at `/accounts/login/`, then redirect to `/panel/`.

Deployment (Render): Build Command must be `bash build.sh`, which runs pip install,
`collectstatic` and `migrate`. Start command: `gunicorn config.wsgi`. WhiteNoise only serves
what `collectstatic` put in `staticfiles/`. If that step is skipped, every `/static/` URL
returns 404: the admin loses its styles and the public site loses `custom.css`.

Never read or commit `.env`. `backup.sql` / `backup_neon.sql` are committed PostgreSQL dumps
(local and Neon), not loaded by anything; do not modify them as part of code changes.

## Data model (`horarios/models.py`)

```
Carrera (codigo unique, duracion_anos 3|4|5; plan_por_defecto FK→PlanEstudio, nullable, SET_NULL)
└── PlanEstudio (FK carrera, related_name 'planes'; codigo blank OK, unique per carrera when non-empty;
                 dicta_ano_1..dicta_ano_5 booleans = years currently taught with this plan)
    └── Materia (FK plan; ano 1–5; cuatrimestre 1|2|3=Anual; docente FK→User, nullable)
        └── Horario (OneToOne materia; primer_dia_actividades)
            └── HorarioBloque (FK horario; dia_semana lunes..sabado; hora_inicio/fin; aula FK→Aula, nullable)
Aula (ubicacion choice, planta choice, nombre; unique together)
MateriaAsignacion (usuario, materia) unique together — which editor may edit which materia
DirectorCarrera (usuario, carrera) unique together — directors edit every materia of their carrera
PerfilEditor (OneToOne usuario; creado_por FK→User) — which manager created a user
```

- **Materias belong to a plan, not to a carrera.** `Materia.carrera` and `Materia.carrera_id` are
  read-only *properties* (`self.plan.carrera`), so templates can keep using `materia.carrera.nombre`.
  ORM lookups have to go through the plan: `plan__carrera=`, `materia__plan__carrera`,
  `Count('planes__materias')`, and `select_related('plan__carrera')` to avoid a query per row.
  `Materia.objects.filter(carrera=...)` and `carrera.materias` no longer exist. Every new carrera
  starts with an empty-code plan (`carrera_create` and `actualizar_carreras` create it). Migrations
  0013–0015 created one plan per carrera and moved every materia into it. Plan codes are entered in
  `/admin/` → Planes de estudios, where `codigo` is editable from the list.
- **Years in progress**: each plan marks which years are currently taught (`dicta_ano_N`, default
  True; two plans of the same carrera may teach the same year). Use `q_materias_en_dictado(prefijo)`
  from `models.py` to filter (`prefijo='materia__'` when starting from `Horario`). It is applied in
  the public calendar (`carrera_detail`: year tabs only list taught years; one column per plan teaching
  the selected year), in `horario_materia_list` (default; the "incluir años que no se dictan"
  checkbox shows the rest with a "No se dicta" badge), in the director dashboard counts and in
  `_datos_sin_horario`. The exports still show every materia.
  The flags are edited from the `/admin/` → Planes de estudios list (`list_editable`).
- **Default plan**: the public `plan_estudio` page shows one plan: `?plan=<id>` if it belongs to the carrera,
  otherwise `Carrera.plan_a_mostrar()`, which is `Carrera.plan_por_defecto` or, if that is empty, the oldest plan
  (lowest pk). It shows a plan selector when the carrera has 2+ plans and a "No se dicta actualmente" badge on
  years the plan doesn't teach. The default is a FK on Carrera, so there is only one per carrera by construction.
  `Carrera.clean()` rejects a plan from another carrera. `PlanEstudio.es_por_defecto` is the read-only
  property shown in the Planes admin. Admins assign it from the `/admin/` → Carreras list (`list_editable`).
  `CarreraAdminForm` limits each row's select to that carrera's plans. `get_changelist_form` has to pass the
  form explicitly, because Django's changelist ignores `ModelAdmin.form`. The first plan of a new carrera
  (`carrera_create`, `actualizar_carreras`, `importar_materias`) becomes its `plan_por_defecto`. Migrations
  0018–0019 moved the earlier `PlanEstudio.por_defecto` boolean into this FK.
- Exactly one `Horario` per `Materia`, accessed as `materia.horario` (raises if missing —
  views use `getattr(materia, 'horario', None)` or `hasattr`).
- `cuatrimestre == 3` (Anual) materias are shown in **both** semesters of the public calendar.
- `HorarioBloque.DIA_CHOICES` order is the canonical day order; `views.DIA_ORDER` derives from it.
  Ordering by `dia_semana` in the DB is alphabetical, so views re-sort with `DIA_ORDER`.

## Roles and permissions

Roles are Django `Group`s: `admin`, `manager`, `editor`, `director`, all created by data migrations
(0002, 0007 and 0012). Superusers count as admin. Helpers are in `horarios/decorators.py`:

| Decorator / helper | Allows |
|---|---|
| `admin_required`, `is_admin` | superuser or `admin` group |
| `manager_or_admin_required`, `is_manager_or_admin` | + `manager` |
| `editor_or_admin_required` | + `manager`, `editor`, `director` (any panel user) |
| `puede_editar_materia(user, materia)` | admin, assigned editor, or director of the materia's carrera |
| `filtro_materias_editables(user)` | `Q` over `Materia` for the same rule (non-admins) |

Object-level rules are enforced **inside views**, not by decorators. Preserve them when you
change or add views:

- Non-admins may only edit or delete a `Horario` when `puede_editar_materia` allows it. That means a
  `MateriaAsignacion` for that materia, or being in the `director` group with a `DirectorCarrera`
  row for the carrera of the materia's plan, which covers every plan of that carrera. This applies to managers too. In `horario_materia_list` the carrera dropdown
  only lists the careers the user can edit, and it is preselected when there is only one.
- Only admins create directors: the role `director` plus the field "Carreras que dirige" in the user form,
  synced by `_CarrerasDirigidasMixin` in `forms.py`. Changing the role away from director deletes
  the user's `DirectorCarrera` rows.
- Managers see, edit and delete only the users whose `PerfilEditor.creado_por` is themselves, and
  only those users' assignments. They cannot touch admins and can only grant the `editor` role
  (`ROL_CHOICES_MANAGER` in `forms.py`).
- Careers, materias and aulas CRUD is admin-only. Reports are for managers and admins.
- `aula_crear_inline` (JSON endpoint used from the schedule editor) is open to any panel user.

Side effect to keep in mind: `views._guardar_asignaciones` replaces all of a user's assignments
and **also sets `Materia.docente`** to that user for the assigned materias, clearing it on removed ones.

## Code layout and conventions

- `horarios/views.py` holds every view as a function-based view (no CBVs), grouped by section
  comments (`# ─── Reportes ───`). URL names are defined in `horarios/urls.py`; templates refer to
  them by name.
- Templates: `horarios/templates/horarios/`. Public pages sit at the top level, the staff panel
  lives under `admin_panel/<entity>/{list,form,confirm_delete}.html`, and reports under `reportes/`
  (with `reportes/pdf/` as the simplified HTML for xhtml2pdf). All extend `base.html`.
- Forms (`forms.py`) are ModelForms whose Bootstrap classes are set through widget attrs
  (`BS_INPUT`, `BS_SELECT`). `HorarioBloqueFormSet` is an inline formset with prefix `bloques`
  and `min_num=1`. `admin_panel/horario/form.html` adds rows client-side by cloning a
  `__prefix__` template and bumping `TOTAL_FORMS`, and it creates aulas through `fetch` to `aula_crear_inline`.
  Keep the field names in that template in sync with `HorarioBloqueForm`.
- Calendar layout (`carrera_detail`, `aula_detail`) is computed **server-side**: 80 px per hour
  (`_CAL_PX_PER_HOUR`), minimum block height 28 px, and colors cycle through `cal-*` CSS classes
  defined inline in each of those two templates (not in `custom.css`). `carrera_detail` uses the
  helpers `_bloques_por_dia` and `_posicionar` and renders **one calendar column per plan** that teaches the
  selected year, default plan first (`Carrera.plan_a_mostrar()`). Carreras have at most two plans. All
  columns share one time range so rows line up, and with two columns the template adds `cal-compacto`
  (narrower days, side by side from `xl`, stacked below that). `aula_detail` still has its own copy of the logic.
- `aula_detail` merges blocks with the same day, time and materia name (the same course
  listed under several careers) into one entry.
- Reports have three variants each (HTML, `/excel/`, `/pdf/`) built from a shared `_datos_*()`
  helper. Admin-only exports also live here: `reporte_horarios_carrera_excel` (one .xlsx per
  career, one sheet per year) and `reporte_horarios_todas_zip` (a ZIP of all of them), both
  built by `_workbook_horarios_carrera`. `_datos_conflictos` flags overlapping blocks in the same aula and day, **except** when both
  materias have the same `docente` (treated as a shared or merged class).
- Heavy imports (`openpyxl`, `xhtml2pdf`) happen inside the export view functions.
- `horarios/admin.py` registers every model in the Django admin (`/admin/`) and replaces the
  default `User` admin with `UsuarioAdmin`, which adds role, profile, carreras and assignments inlines.
  Counts in the changelists come from `get_queryset` annotations or `list_select_related` to
  avoid a query per row. `search_fields` must point to text fields (`docente__last_name`), never
  to a FK such as `docente`, which raises a `FieldError` on search. `DjangoAdminTests` loads every changelist.

## Known inconsistencies (don't be surprised)

- The career list is duplicated, and the copies don't match: migration `0002_initial_data`, `actualizar_carreras.CARRERAS`
  (a subset, with different durations), and `importar_materias.PLANES_VIGENTES`
  (code → plan URL). The README says there are 29 careers. Treat `actualizar_carreras` as the current source of durations.
- `MIDDLEWARE` lists `SecurityMiddleware` twice. `requirements.txt` lists both `psycopg` and
  `psycopg2-binary`, and lists `python-decouple` twice.
- The README predates `Aula`, `PerfilEditor`, reports and the `manager` scoping rules.
- `ToDos.txt` holds the backlog: accent-insensitive search, email notifications, classroom capacity.
