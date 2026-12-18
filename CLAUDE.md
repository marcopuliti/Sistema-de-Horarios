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
  local static files are `horarios/static/horarios/css/custom.css` and the faculty logos in `horarios/static/horarios/img/`
  (`logo_fcfmyn_{rojo,blanco,negro}.png` full logo, `emblema_fcfmyn_*.png` emblem only, `favicon.png`).
- Brand colour is the FCFMyN red `#9f1d15` (`--fcfmyn-rojo` in `custom.css`). Bootstrap 5.3 compiles button, checkbox,
  focus and table colours, so `custom.css` overrides their component variables (`--bs-btn-*`, `.form-check-input:checked`,
  `.table-primary`, ...) and not just `--bs-primary`. Use `var(--fcfmyn-rojo)` instead of hard-coding blues in templates.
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
python manage.py importar_directores directores.xlsx [--dry-run]  # .xlsx or .csv
python manage.py aplicar_transiciones [--anio 2027]   # apply transition plans now (the site does it daily)
python manage.py importar_aulas aulas.tsv [--dry-run]   # Edificio / Planta / Aula; .xlsx, .csv or .tsv
#   Buildings are matched to existing ones by name or by dotted abbreviation ("Comedor Univ."; only words
#   ending in "." are prefixes, so "Bloque I" never matches "Bloque II"); otherwise a new building is created.
#   Floors are normalized ("PB" → "Planta baja", "2do piso" → "2° Piso"). Existing (ubicacion, planta, nombre) rows are skipped.
```

`importar_directores` reads Carrera (code or full name) / Nombre / Apellido (optional) / Email.
It creates accounts with username = email = initial password, adds them to the `director` group
and creates `DirectorCarrera` rows. Academic titles (Dr., Mg., Ing.) are stripped from the names.
Existing accounts get the role added and keep their password. The career directors were loaded
into production on 2026-12-17 from a local, gitignored `directores.xlsx` that maps each director to a career code
(`*.xlsx` is gitignored because these sheets hold personal emails). Shared text helpers (`normalizar`,
`limpiar`, `separar_nombre`, `orden_planta`) live in `horarios/utils.py`.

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
Carrera (codigo unique; plan_por_defecto FK→PlanEstudio, nullable, SET_NULL) — no duration of its own
└── PlanEstudio (FK carrera, related_name 'planes'; duracion_anos 1–5; codigo blank OK, unique per carrera when non-empty;
                 dicta_ano_1..dicta_ano_5 booleans = years currently taught with this plan)
    └── Materia (FK plan; ano 1–5; cuatrimestre 1|2|3=Anual; docente_nombre, docente_email — free text)
        └── Horario (OneToOne materia; primer_dia_actividades)
            └── HorarioBloque (FK horario; dia_semana lunes..sabado; hora_inicio/fin; aula FK→Aula, nullable)
Aula (ubicacion = building, planta = floor, both free text; nombre; unique together;
      aprobada, creada_por, creada_el for classrooms proposed from the schedule form)
DirectorCarrera (usuario, carrera) unique together — directors edit every materia of their carrera
PlanTransicion (OneToOne carrera; anio_aplicado)
└── TransicionDictado (FK transicion; anio = calendar year; FK plan; dicta_ano_1..5) unique (transicion, anio, plan)
BloqueIngreso (FK carrera; tipo 'matematica' | 'taller'; dia_semana; hora_inicio/fin; aula FK, nullable)
      — at most one 'taller' per carrera (conditional UniqueConstraint)
ConsultaIngreso (dia_semana; hora_inicio/fin; aulas M2M→Aula) — consultation classes common to every carrera
```

- **Materias belong to a plan, not to a carrera.** `Materia.carrera` and `Materia.carrera_id` are
  read-only *properties* (`self.plan.carrera`), so templates can keep using `materia.carrera.nombre`.
  ORM lookups have to go through the plan: `plan__carrera=`, `materia__plan__carrera`,
  `Count('planes__materias')`, and `select_related('plan__carrera')` to avoid a query per row.
  `Materia.objects.filter(carrera=...)` and `carrera.materias` no longer exist. Every new carrera
  starts with an empty-code plan (`carrera_create` and `actualizar_carreras` create it). Migrations
  0013–0015 created one plan per carrera and moved every materia into it. Plans are managed in the
  panel at `/panel/planes/` (`plan_*` views, `PlanEstudioForm`: code, years taught and an "es_por_defecto"
  checkbox that sets or clears `Carrera.plan_por_defecto`; a plan's carrera can't be changed once created)
  or in `/admin/` → Planes de estudios (code and years editable from the list). `str(materia)` includes
  the plan ("Algebra I (03025 · Plan 6/24 – 1° año, 1° cuat.)") so same-named materias of two plans
  can be told apart in selects. Querysets that render materias in a select need `select_related('plan__carrera')`.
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
- **Transition plans** (`PlanTransicion`): a table with one row per calendar year and one column per plan,
  saying which years of each plan are taught that year. `horarios/transicion.py` →
  `aplicar_planes_de_transicion(anio=None, carrera=None)` copies the current year's row into each plan's
  `dicta_ano_N`. Plans with no cell that year, and carreras with no row for that year, are left alone. It runs when the
  table is saved (`transicion_editar`, `/panel/carreras/<id>/transicion/`, or the Django admin) and once a day
  per process through `AplicarTransicionesMiddleware`, keyed in the default LocMem cache, so years
  switch by themselves on January 1. While a transition row exists for the current year, `PlanEstudioForm` disables the
  `dicta_ano_N` checkboxes. In tests, call `aplicar_planes_de_transicion(anio=...)` directly, and use `cache.clear()`
  to exercise the middleware.
- **Duration belongs to the plan** (`PlanEstudio.duracion_anos`). Migrations 0027–0028 copied each carrera's old duration into its
  plans and dropped `Carrera.duracion_anos`. Two plans of the same carrera can last different numbers of years (Fotografía's
  2-year plan next to the 3-year 15/15). `anos_dictados`, the public plan page, the transition table columns and the plan
  form's year checkboxes all stop at the plan's own duration, and `PlanEstudioForm.clean()` unticks years beyond it.
  Where a carrera-level number is needed (calendar tabs, Excel sheets), use `Carrera.duracion_maxima`, the longest plan.
  Use `Carrera.duracion_texto` ("3 años" / "2 a 3 años") for display. `carrera_create` asks for the initial plan's duration
  (`duracion_plan`), and `importar_materias` sets a newly created plan's duration to its last year.
- Exactly one `Horario` per `Materia`, accessed as `materia.horario` (raises if missing —
  views use `getattr(materia, 'horario', None)` or `hasattr`).
- `cuatrimestre == 3` (Anual) materias are shown in **both** semesters of the public calendar.
- `HorarioBloque.DIA_CHOICES` order is the canonical day order; `views.DIA_ORDER` derives from it.
  Ordering by `dia_semana` in the DB is alphabetical, so views re-sort with `DIA_ORDER`.

## Roles and permissions

There are three roles, all Django `Group`s: `admin`, `director` and `ingreso` (Coordinación de ingreso, migration 0025).
Superusers count as admin. The
`editor` and `manager` roles, per-materia assignments (`MateriaAsignacion`), `PerfilEditor` and the
`importar_docentes`/`plantilla_docentes` commands were removed on 2026-12-18 by migrations 0022–0023.
Assignments are **whole careers** (`DirectorCarrera`), chosen in the user form. Helpers are in `horarios/decorators.py`:

| Decorator / helper | Allows |
|---|---|
| `admin_required`, `is_admin` | superuser or `admin` group |
| `director_or_admin_required` | admin or `director` (regular schedules) |
| `panel_required` | admin, `director` or `ingreso` (dashboard, ingreso views) |
| `puede_editar_ingreso(user, carrera, tipo)` | Matemática: admin or `ingreso`. Taller: admin or that carrera's director |
| `puede_editar_materia(user, materia)` | admin, or director of the materia's carrera |
| `filtro_materias_editables(user)` | `Q` over `Materia` for the same rule (directors) |

Object-level rules are enforced **inside views**, not by decorators. Preserve them when you
change or add views:

- Directors may only edit or delete a `Horario` when `puede_editar_materia` allows it: being in the
  `director` group with a `DirectorCarrera` row for the carrera of the materia's plan, which covers every plan of
  that carrera. In `horario_materia_list` the carrera dropdown only lists the director's careers, and it is
  preselected when there is only one.
- Only admins manage users (`/panel/usuarios/`). `_UsuarioBaseForm` in `forms.py` has a role field
  (Director de carrera, Coordinación de ingreso or Administrador) and "Carreras asignadas" checkboxes, used by directors only, synced to `DirectorCarrera`. A director needs at least
  one career, and switching a user to admin deletes their `DirectorCarrera` rows. Admins can't delete themselves.
- Careers, plans, materias, aulas, users and reports are admin-only.
- **Ingreso** (entry course) is not a Carrera row, so it stays out of reports, exports and counts. It is a highlighted full-width
  box on the public home linking to `/ingreso/` (pick a carrera) and then `/ingreso/<id>/`, which shows that carrera's
  Matemática blocks as a list plus a weekly grid, and its single taller disciplinar. In the panel, `/panel/ingreso/` shows the
  status per carrera and `/panel/ingreso/<id>/<matematica|taller>/` edits the blocks (`ingreso_editar`). It reuses
  `_bloque_row.html` and `_aula_cascada_js.html` with prefix `bloques`, and `data-max="1"` caps the taller at one row.
  Saving Matemática can copy the same blocks to other carreras (`copiar_a`). **Consultation classes** (`ConsultaIngreso`)
  are not tied to a carrera: every `/ingreso/<id>/` page lists them with all their classrooms and adds them to
  the weekly grid ("Clase de consulta", "N aulas", with the full list in the block's `detalle` tooltip). Admin or `ingreso`
  manage them at `/panel/ingreso/consultas/` (`consulta_*` views, `ConsultaIngresoForm`: classroom checkboxes grouped by
  building, plus optional free-text fields for one new classroom, proposed through `Aula.buscar_o_proponer`). `aula_vincular`
  and the pending classroom list also cover `BloqueIngreso` and `ConsultaIngreso.aulas`.
- **TV screens** (`horarios/pantallas.py`): airport-board-style 1920×1080 JPGs for the faculty TV, played from a USB stick as
  a photo slideshow. There are two contents in `CONTENIDOS`, each with its own columns:
  - `'ingreso'`: Matemática blocks, one row per block, grouped and alphabetised by carrera; carreras without blocks show
    "A CONFIRMAR".
  - `'primer_anio'`: per carrera (and per plan when two plans teach year 1, i.e. `plan.dicta(1)`), a title row followed by the
    week of 1st-year, 1st-semester and annual materias sorted by day and time (DÍA · HORARIO · MATERIA · AULA). Materias with
    no schedule are listed last as "A CONFIRMAR".

  Rows are dicts. The `principal` key fills the first column, which is shown only when it changes and also drives the
  alternating shading. `{'titulo': ...}` rows draw a section band. `paginar()` spreads rows evenly without splitting groups;
  a group that doesn't fit gets its title repeated with "(cont.)". Drawn with Pillow, using the Bitstream Vera font bundled
  with reportlab (an xhtml2pdf dependency, so it also exists on Render) and the white emblem. Admin or `ingreso` use
  `/panel/ingreso/pantallas/?contenido=…` (also linked from Reportes) for previews, an editable title (default
  `titulo_por_defecto(contenido=…)`; from July on it uses next year) and a ZIP download (`<contenido>_01.jpg`…).
- **Proposed classrooms**: any panel user can propose a new building, floor or classroom from the schedule
  form. If the user isn't an admin, the classroom is created with `aprobada=False` and the horario uses it right
  away. Admins review proposals at `/panel/aulas/pendientes/` (`aula_pendiente_list`): `aula_aceptar` sets
  `aprobada=True`, and `aula_vincular` moves its `HorarioBloque`s to an approved classroom and deletes the
  proposal. The admin dashboard shows the pending count. Pending classrooms are left out of the public
  `aula_list`. `Aula.buscar_o_proponer()` reuses an existing classroom when building, floor and name match
  ignoring case and accents, so typing an existing classroom never creates a proposal. Migrations 0020–0021 turned the old
  building and floor codes (`bloque_ii`, `pb`) into free text ("Bloque II", "Planta baja").

The responsible teacher of a materia is free text (`Materia.docente_nombre`, `Materia.docente_email`); teachers are not users.
Directors fill it in on the schedule form: `HorarioForm` has extra `docente_nombre`/`docente_email` fields, initialised from the
materia and saved back onto it by `horario_editar`. Admins can also edit it in the materia form. It shows up in calendar blocks
when there is room, in the tooltip with the email, in the "Docentes responsables e inicio de actividades" table under each
calendar column (with a mailto link), and in the Excel exports. Migrations 0029–0030 replaced the old `Materia.docente` FK to
`User` (copying name and email). The conflict report treats overlaps as the same class when the normalised `docente_nombre`
matches.

## Code layout and conventions

- `horarios/views.py` holds every view as a function-based view (no CBVs), grouped by section
  comments (`# ─── Reportes ───`). URL names are defined in `horarios/urls.py`; templates refer to
  them by name.
- Templates: `horarios/templates/horarios/`. Public pages sit at the top level, the staff panel
  lives under `admin_panel/<entity>/{list,form,confirm_delete}.html`, and reports under `reportes/`
  (with `reportes/pdf/` as the simplified HTML for xhtml2pdf). All extend `base.html`.
- Forms (`forms.py`) are ModelForms whose Bootstrap classes are set through widget attrs
  (`BS_INPUT`, `BS_SELECT`). `HorarioBloqueFormSet` is an inline formset with prefix `bloques`
  and `min_num=1`. Its forms take `usuario` through `form_kwargs`. `HorarioBloqueForm` replaces the `aula` FK with
  the cascading fields `edificio`/`edificio_nuevo`, `planta`/`planta_nueva` and `aula_elegida`/`aula_nueva`,
  where `'__nuevo__'` is the "Otro…" option and `'__vacia__'` means no floor. The classroom is resolved or
  proposed in `save()`. Each row is rendered by `horario/_bloque_row.html`, for existing forms and for
  `formset.empty_form` alike; the JS clones the latter and fills the selects from the `aulas-data`
  JSON. Removing a new row only drops it from the DOM; `TOTAL_FORMS` is left alone, because empty forms are ignored.
  `horario_editar` saves the horario and its bloques in one transaction. The classroom cascade lives in
  `AulaCascadaMixin` (fields added in `_iniciar_aula`), shared by `HorarioBloqueForm` and `BloqueIngresoForm`. Its JS is
  `horario/_aula_cascada_js.html`. The weekly-grid CSS is `_calendario_css.html` (used by `carrera_detail` and the ingreso
  page), and `_calendario_grilla.html` renders a grid dict built by `_posicionar`.
- Calendar layout (`carrera_detail`, `aula_detail`) is computed **server-side**: 80 px per hour
  (`_CAL_PX_PER_HOUR`), minimum block height 28 px, and colors cycle through `cal-*` CSS classes
  defined inline in each of those two templates (not in `custom.css`). `carrera_detail` uses the
  helpers `_bloques_por_dia` and `_posicionar` and renders **one calendar column per plan** that teaches the
  selected year, default plan first (`Carrera.plan_a_mostrar()`). Carreras have at most two plans. All
  columns share one time range so rows line up, and with two columns the template adds `cal-compacto`
  (narrower days, side by side from `xl`, stacked below that). `aula_detail` still has its own copy of the logic.
  Every weekly grid (`carrera_detail`, `aula_detail` and the ingreso page) runs from 08:00 to 20:00 by default and stretches when
  a block falls outside that range (`_rango_grilla`). `_fusionar_comisiones` merges entries with the same name, day and time into one
  entry whose `aulas` list holds every classroom (the commissions students can choose from). `_posicionar` sets
  `mostrar_lugar`/`mostrar_docente` from the space left, and `_repartir_carriles` puts genuinely overlapping blocks side by side
  (`carriles`, `izq`, `ancho`). The percentages are pre-formatted strings, because the es-ar locale would print `33,33` and break the CSS.
  The ingreso list and the TV screens group commissions the same way ("3 comisiones, elegí una", "Aulas 51 / 57 / 58").
  Inside a block the classroom has its own line (`cal-block-aula`, door icon plus `aula.nombre`), with `aula.lugar`
  ("Bloque I · Planta baja") below it when the block is at least 69 px tall. Blocks under 54 px put the classroom name next to the
  time. The full `str(aula)` stays in the tooltip.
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
- Keep `README.md` (in Spanish, for whoever installs or maintains the system) in sync when roles, features or commands change.
- `ToDos.txt` holds the backlog: accent-insensitive search, email notifications, classroom capacity.
