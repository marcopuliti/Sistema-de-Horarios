import re
import unicodedata


def normalizar(texto):
    """Minúsculas, sin acentos y con espacios colapsados, para comparar nombres."""
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', texto).strip().lower()


def limpiar(texto):
    """Espacios colapsados y sin bordes, conservando mayúsculas y acentos."""
    return re.sub(r'\s+', ' ', str(texto or '')).strip()


def orden_planta(planta):
    """Clave para ordenar plantas: planta baja primero, después por número de piso."""
    t = normalizar(planta)
    if not t:
        return (0, 0, '')
    if 'baja' in t or t == 'pb':
        return (1, 0, t)
    if 'subsuelo' in t or 'sotano' in t:
        return (0, 1, t)
    m = re.search(r'\d+', t)
    return (2, int(m.group()) if m else 99, t)


def separar_nombre(nombre):
    """'Apellido, Nombre' → (Nombre, Apellido); sin coma queda todo como nombre."""
    nombre = limpiar(nombre)
    if ',' in nombre:
        apellido, _, nombres = nombre.partition(',')
        return nombres.strip()[:150], apellido.strip()[:150]
    return nombre[:150], ''
