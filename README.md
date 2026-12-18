# Sistema de Horarios – FCFMyN UNSL

Aplicación web para cargar y publicar los horarios de cursado de las carreras de la **Facultad de Ciencias Físico Matemáticas y Naturales** de la Universidad Nacional de San Luis, además de los horarios del **curso de ingreso**.

Cualquier persona puede consultar los horarios sin iniciar sesión. Los directores de carrera, la Coordinación de ingreso y los administradores los cargan desde un panel propio (`/panel/`).

## Stack

- **Backend:** Python 3 + Django 6 (una sola app: `horarios`; configuración en `config/`)
- **Base de datos:** PostgreSQL (en producción, Neon), vía `dj-database-url`
- **Frontend:** plantillas de Django con Bootstrap 5.3 y Bootstrap Icons, cargados por CDN (no hay paso de build de JavaScript)
- **Exportaciones:** `openpyxl` (Excel), `xhtml2pdf` (PDF) y `Pillow` (imágenes para el televisor)
- **Despliegue:** Render, con `gunicorn` y `whitenoise`
- **Configuración:** `python-decouple` (archivo `.env`)

---

## Qué hace

### Sitio público

| Página | URL | Contenido |
|---|---|---|
| Inicio | `/` | Recuadro destacado de **Ingreso** y listado de carreras |
| Horarios de una carrera | `/carrera/<id>/` | Calendario semanal por año y cuatrimestre. Si dos planes dictan el mismo año, aparece una columna por plan. Incluye la tabla de docentes responsables, contacto e inicio de actividades |
| Plan de estudios | `/carrera/<id>/plan/` | Materias por año y cuatrimestre del plan por defecto, con selector para ver los otros planes |
| Aulas | `/aulas/` y `/aulas/<id>/` | Ocupación semanal de cada aula |
| Ingreso | `/ingreso/` y `/ingreso/<id>/` | Por carrera: curso de Matemática (con sus comisiones), taller disciplinar y clases de consulta (comunes a todas las carreras) |

Los calendarios semanales muestran de 8 a 20 h y se extienden si algún bloque queda fuera de ese rango. Si una misma clase se dicta a la misma hora en varias aulas (comisiones), aparece como un solo bloque con todas las aulas. Las clases distintas que se superponen se dibujan una al lado de la otra.

### Panel de gestión (`/panel/`)

- **Horarios:** cada director carga los días, horarios y aulas de las materias de sus carreras, además del docente responsable y su email. El aula se elige en tres pasos (edificio → planta → aula). Si falta alguna, se puede escribir una nueva, que queda **pendiente de revisión**.
- **Aulas nuevas para revisar** (admin): el admin acepta las aulas propuestas o las vincula con un aula existente. Mientras tanto, el horario las muestra igual.
- **Planes de estudios** (admin): cada carrera puede tener varios planes, cada uno con su **duración**, los **años que dicta actualmente** y uno marcado como **plan por defecto**.
- **Plan de transición** (admin): tabla con una fila por año calendario que indica qué años dicta cada plan. La fila del año en curso se aplica sola y cambia sola cada 1° de enero.
- **Ingreso:** la Coordinación de ingreso carga el curso de Matemática de cada carrera (puede copiar el mismo horario a varias carreras) y las clases de consulta. Cada director carga el día y horario del taller disciplinar de su carrera.
- **Pantallas para el televisor:** genera imágenes JPG en Full HD, con estilo de tablero de aeropuerto, para mostrar desde un pendrive. Hay dos versiones: curso de ingreso, y 1° año – 1° cuatrimestre.
- **Reportes** (admin): materias sin horario, ocupación de aulas y conflictos de aula, en HTML, Excel y PDF. También el Excel de horarios por carrera, con una hoja por año, o un ZIP con todas las carreras.
- **Usuarios** (admin): alta de usuarios con su rol y, en el caso de los directores, sus carreras asignadas.

---

## Roles

| Rol | Grupo | Puede |
|---|---|---|
| **Administrador** | `admin` (o superusuario) | Todo: carreras, planes, materias, aulas, usuarios, reportes, transiciones y revisión de aulas |
| **Director de carrera** | `director` | Cargar los horarios de todas las materias, de todos los planes, de las carreras que tiene asignadas, y el taller disciplinar de ingreso de esas carreras |
| **Coordinación de ingreso** | `ingreso` | Cargar el curso de ingreso en Matemática de todas las carreras y las clases de consulta, y generar las pantallas para el televisor |
| **Público** | — | Ver los horarios (solo lectura) |

Las asignaciones son por **carrera completa** y se eligen al crear o editar el usuario. Al primer ingreso, un usuario cuya contraseña sea igual a su email es obligado a cambiarla.

---

## Modelo de datos

```
Carrera
└── PlanEstudio            (duración, años en dictado, código; Carrera.plan_por_defecto)
    └── Materia            (año, cuatrimestre 1/2/anual, docente responsable y email)
        └── Horario        (primer día de actividades)
            └── HorarioBloque   (día, hora inicio/fin, aula)

Aula                       (edificio, planta, nombre; aprobada o pendiente de revisión)
DirectorCarrera            (usuario ↔ carrera)
PlanTransicion → TransicionDictado   (año calendario × plan → años que se dictan)
BloqueIngreso              (carrera; curso de Matemática o taller disciplinar)
ConsultaIngreso            (clases de consulta del ingreso, con varias aulas)
```

- La **duración** pertenece a cada plan de estudios: dos planes de la misma carrera pueden durar distinto.
- Las materias **anuales** (`cuatrimestre = 3`) aparecen en los dos cuatrimestres del calendario.
- El calendario y los reportes muestran solo las materias de los **años que se están dictando** en cada plan.

---

## Instalación local

### 1. Entorno virtual y dependencias

```bash
git clone <url-del-repo>
cd Sistema-de-Horarios
python -m venv venv
venv\Scripts\activate          # Windows (PowerShell: venv\Scripts\Activate.ps1)
# source venv/bin/activate     # Linux / Mac
pip install -r requirements.txt
```

### 2. Variables de entorno

Copiá `.env.example` como `.env` y completalo:

```env
SECRET_KEY=una-clave-larga-y-secreta
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgres://usuario:contraseña@localhost:5432/sistema_horarios
```

`DATABASE_URL` es **obligatoria**: sin ella Django no arranca.

> **Cuidado:** si tu `.env` apunta a la base de producción, todo lo que hagas con el servidor local se guarda en producción. Para probar sin riesgo, usá una base SQLite local solo para esa terminal:
>
> ```powershell
> $env:DATABASE_URL = "sqlite:///db.sqlite3"     # PowerShell
> ```
> ```bash
> export DATABASE_URL=sqlite:///db.sqlite3       # bash
> ```

### 3. Base de datos, usuario y servidor

```bash
python manage.py migrate            # crea las tablas, los grupos de roles y las carreras
python manage.py createsuperuser
python manage.py runserver          # http://127.0.0.1:8000
```

Para cargar las materias de los planes vigentes desde planesestudio.unsl.edu.ar, ver `importar_materias` más abajo.

---

## Comandos de gestión

| Comando | Para qué |
|---|---|
| `python manage.py importar_materias` | Importa materias desde planesestudio.unsl.edu.ar a los planes de cada carrera |
| `python manage.py importar_materias --carrera 03025 --plan 13/08 --url "<url del plan>" --dry-run -v 2` | Importa un plan puntual, a partir de la URL de su página (`--dry-run` muestra lo que haría sin guardar) |
| `python manage.py importar_directores directores.xlsx --dry-run` | Crea cuentas de directores desde un Excel o CSV con Carrera, Nombre y Email. El usuario y la contraseña inicial son el email |
| `python manage.py importar_aulas aulas.tsv --dry-run` | Carga aulas desde un Excel, CSV o TSV con Edificio, Planta y Aula |
| `python manage.py aplicar_transiciones [--anio 2027]` | Aplica en el momento los planes de transición (el sitio ya lo hace solo una vez por día) |
| `python manage.py actualizar_carreras` | Crea o actualiza las carreras de la facultad |

Los importadores no duplican datos si se corren dos veces y tienen `--dry-run` para revisar antes de guardar. `importar_directores` e `importar_aulas` reconocen carreras, edificios y plantas sin importar mayúsculas ni acentos, y entienden abreviaturas como "Comedor Univ." o "PB".

---

## Tests

Los tests crean su propia base de datos. Para que nunca toquen la base del `.env`, corrélos con SQLite:

```powershell
$env:DATABASE_URL = "sqlite:///test.db"; python manage.py test horarios
```

---

## Despliegue en Render

- **Build Command:** `bash build.sh` (instala dependencias, ejecuta `collectstatic` y aplica las migraciones)
- **Start Command:** `gunicorn config.wsgi`
- **Variables de entorno:** `DATABASE_URL`, `SECRET_KEY`, `DEBUG=False` y `ALLOWED_HOSTS`

Los archivos estáticos (CSS, logos de la facultad) los sirve WhiteNoise desde `staticfiles/`. Si el build no ejecuta `collectstatic`, el sitio y el admin se ven sin estilos.

Las migraciones se aplican en cada deploy. Si un build falla, Render mantiene publicada la versión anterior.

---

## Estructura del proyecto

```
config/                         Configuración de Django (settings, urls)
horarios/
├── models.py                   Modelo de datos
├── views.py                    Vistas públicas, panel y reportes
├── forms.py                    Formularios (incluye la selección de aula en cascada)
├── decorators.py               Permisos por rol
├── transicion.py               Aplicación automática de los planes de transición
├── pantallas.py                Imágenes para el televisor
├── middleware.py               Cambio de contraseña obligatorio
├── utils.py                    Utilidades de texto
├── admin.py                    Admin de Django (/admin/)
├── management/commands/        Comandos de gestión
├── migrations/
├── static/horarios/            CSS y logos de la facultad
└── templates/horarios/
    ├── (páginas públicas)
    ├── admin_panel/            Panel de gestión
    └── reportes/               Reportes (HTML y PDF)
build.sh                        Script de build para Render
```

Para trabajar en el código, `CLAUDE.md` explica las convenciones y las decisiones de diseño más importantes.

---

## Autor

Desarrollado por **Marco Puliti Lartigue** para la Facultad de Ciencias Físico Matemáticas y Naturales – Universidad Nacional de San Luis.
