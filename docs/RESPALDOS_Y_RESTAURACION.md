# Respaldos y restauración

Todo lo importante del sistema (productos, lotes, movimientos, personas, bitácora e **imágenes de productos**) vive en **una sola cosa: la base de datos PostgreSQL**. El código está en GitHub y se puede reconstruir; los datos, no. Por eso este documento trata de cuidar la base.

> Los comandos de esta guía se probaron el 8/12/2026: se respaldó una base con 100 productos, lotes y movimientos, se restauró en otra base vacía y los totales y el stock calculado coincidieron.

## Qué respaldar y cada cuánto

| Cuándo | Qué hacer |
|---|---|
| **Cada semana** | Un respaldo completo (`pg_dump`, abajo). |
| **Antes de cada actualización** del sistema o de cambios masivos (importar planillas, ordenar el catálogo) | Un respaldo, o una rama de Neon como punto de retorno. |
| **A fin de mes** | Descargar también los reportes de **Catálogo, Inventario, Lotes e Historial** (sección *Reportes*). No sirven para restaurar el sistema, pero son una copia legible por cualquier persona. |

Guarda cada respaldo en **dos lugares distintos** (por ejemplo, un disco externo y una carpeta privada en la nube), con la fecha en el nombre. **No subas respaldos a GitHub**: contienen datos reales. Conserva al menos los últimos 4 semanales y uno por mes.

## Opción A · Respaldo con `pg_dump` (recomendada)

Necesitas las herramientas de cliente de PostgreSQL (`pg_dump` y `pg_restore`), que se instalan con PostgreSQL (en Windows, el instalador oficial permite elegir solo *Command Line Tools*). La versión de `pg_dump` debe ser **igual o superior** a la de la base (Neon indica la suya en el panel del proyecto).

### Hacer el respaldo

En PowerShell, con la cadena de conexión de Neon (la misma de `DATABASE_URL`):

```powershell
pg_dump "postgresql://…cadena…?sslmode=require" -Fc --no-owner -f respaldo_2026-12-08.dump
```

Se crea el archivo `respaldo_2026-12-08.dump` (formato comprimido). Verifica que pese algo razonable (algunos cientos de KB o más).

**Sin instalar nada**, con Docker:

```powershell
docker run --rm -v ${PWD}:/respaldos postgres:16 pg_dump "postgresql://…cadena…?sslmode=require" -Fc --no-owner -f /respaldos/respaldo_2026-12-08.dump
```

### Restaurar un respaldo

Siempre en una base **vacía o de pruebas** primero (por ejemplo, una rama o proyecto nuevo de Neon):

```powershell
pg_restore --no-owner --clean --if-exists -d "postgresql://…cadena de DESTINO…?sslmode=require" respaldo_2026-12-08.dump
```

`--clean --if-exists` reemplaza lo que haya en el destino: **revisa dos veces que la cadena sea la del destino correcto**.

### Comprobar que el respaldo sirve (hazlo una vez al mes)

1. Restaura el último respaldo en una rama o base de pruebas.
2. Apunta una copia local del proyecto a esa base (`DATABASE_URL`) y ejecuta `python manage.py migrate --check` (no debe pedir cambios) y `python manage.py runserver`.
3. Inicia sesión, abre **Inventario** y compara unos productos con la producción. Un respaldo que nunca se probó no es un respaldo.

## Opción B · Funciones de Neon

- **Ramas:** una rama es una copia instantánea de la base. Antes de algo riesgoso, crea una rama (`antes-de-actualizar-fecha`) y, si todo sale bien, bórrala después. Sirve de punto de retorno inmediato.
- **Restauración a un momento anterior:** Neon conserva un historial de cambios durante un tiempo que **depende del plan** (en el gratuito es corto). Sirve para errores recientes, no como archivo a largo plazo; por eso la Opción A sigue siendo necesaria.

Consulta en Neon la ventana de historial vigente de tu plan.

## Si hay que recuperar el sistema (desastre)

1. **Crea una base nueva** (proyecto o rama nueva en Neon) y copia su cadena de conexión.
2. **Restaura** el último respaldo en ella con `pg_restore`.
3. En Render, cambia la variable **`DATABASE_URL`** por la cadena nueva y vuelve a desplegar.
4. Entra al sistema y verifica: inventario, últimos movimientos y que las personas puedan iniciar sesión.
5. Anota qué ocurrió y qué datos se perdieron entre el último respaldo y el incidente; esos movimientos deberán registrarse de nuevo (por eso importa la frecuencia).

Si se perdió el código: se vuelve a descargar de GitHub; no hace falta nada más.

## Qué NO queda en el respaldo

- Las variables de entorno de Render (`SECRET_KEY`, `DATABASE_URL`, claves de correo): guárdalas aparte en un administrador de contraseñas. Si se pierde `SECRET_KEY`, basta crear una nueva (las personas tendrán que volver a iniciar sesión).
- Los archivos del código (están en GitHub).

## Resumen en una línea

**Cada semana y antes de cada cambio: `pg_dump`, guardar en dos lugares y probar la restauración una vez al mes.**
