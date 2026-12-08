# Manual técnico · Riza tus Rizos · Sistema de inventario

Documento para quien deba mantener, extender o desplegar el sistema. Para el uso diario, ver el [Manual de usuario](MANUAL_DE_USUARIO.md); para publicarlo, la [Guía de despliegue](GUIA_DESPLIEGUE.md).

## 1. Visión general

Aplicación web **Django 6.1** con **PostgreSQL**, de una sola base de código y dos aplicaciones (`inventario` y `cuentas`). Se sirve con **gunicorn** y los archivos estáticos con **WhiteNoise**; no necesita servidor aparte para CSS ni imágenes. Las imágenes de los productos se guardan en la propia base de datos (WebP de hasta 900 px), por lo que **no hay archivos subidos en disco** y los respaldos de la base lo incluyen todo.

| Pieza | Elección |
|---|---|
| Lenguaje y framework | Python 3.13 · Django 6.1 |
| Base de datos | PostgreSQL (Neon en la nube, o PostgreSQL local / Docker) |
| Servidor de aplicación | gunicorn |
| Archivos estáticos | WhiteNoise (`collectstatic`) |
| Interfaz | Plantillas Django, CSS propio (`inventario/static/css/estilo.css`), JavaScript sin dependencias |
| Planillas | openpyxl (importar y exportar Excel) |
| Imágenes | Pillow |
| Despliegue previsto | Render (servicio web) + Neon (base de datos); alternativa con Docker |

## 2. Estructura del proyecto

```
config/                 Ajustes (settings.py), URLs raíz, WSGI/ASGI
inventario/             Catálogo, lotes, movimientos, alertas, reportes
  models.py             Producto, Lote, SaldoLote, Movimiento, Ubicacion, Parametro…
  servicios.py          Reglas de negocio de los movimientos (único lugar que cambia saldos)
  servicios_vencimientos.py   Clasificación de lotes por vencimiento
  contenido.py          Conversión de unidades (1000 g = 1 kg) y comparación de duplicados
  importacion.py        Carga desde planilla Excel
  exportaciones.py      Descargas Excel/CSV
  context_processors.py Franja de stock bajo y tiempo de sesión para las plantillas
  templates/, static/   Pantallas y estilos
  management/commands/normalizar_catalogo.py
cuentas/                Personas, roles, grupos, inicio de sesión y bitácora
  models.py             Cuenta, RolSistema, GrupoOrganizacional, Bitacora, IntentoInicioSesion
  middleware.py         Cierre de sesión de administradoras por inactividad
  management/commands/crear_administrador.py
docs/                   Manuales, bitácora de avance y evidencias de pruebas
Dockerfile, docker-compose.yml, docker-entrypoint.sh   Ejecución con Docker
render.yaml, build.sh   Despliegue en Render
```

## 3. Modelo de datos

```
Marca ──┐
Categoria ──┼──< Producto >── UnidadMedida
            │        │
            │        └──< Lote >──< SaldoLote >── Ubicacion >── Sede
            │                 │
            └─────────────────┴──< Movimiento (libro, inmutable) >── usuario responsable
Parametro (valores ajustables)            Secuencia (contadores de códigos SKU y lotes)
```

- **Producto:** nombre, marca, categoría, **subcategoría** (texto libre), formato, contenido neto + unidad, precio, **stock mínimo de tienda y de peluquería**, ficha (descripción, beneficios, modo de uso, composición, ideal para, características), imagen y estado activo. El **SKU** se genera con el código de la marca (p. ej. `ETN-013`).
- **Lote:** pertenece a un producto; tiene identificador automático (`L-000001`), código del fabricante, fecha de vencimiento (opcional) y costo unitario.
- **SaldoLote:** cantidad de un lote en una ubicación. Restricciones de base de datos: único por (lote, ubicación) y **no negativo**.
- **Ubicacion / Sede:** *Tienda* (tipo `venta`), *Peluquería* (tipo `uso_interno`). *En terreno* existe pero está inactiva (ver [Decisiones y alcance](DECISIONES_Y_ALCANCE.md)).
- **Movimiento:** libro de entradas, salidas y traslados. **No se puede modificar ni eliminar** (`save()` y `delete()` lo impiden). Un error se corrige con un movimiento contrario que apunta al original (`corrige_a`). Lleva una `idempotency_key` única para que un doble clic o un reenvío del formulario no registre dos veces.
- **Parametro:** pares clave/valor ajustables por administradoras (hoy, los tres plazos de aviso de vencimiento).

**El stock no se guarda en el producto: se calcula** sumando `SaldoLote`. Los totales por ubicación y los estados (*Disponible*, *Stock bajo*, *Agotado*) salen de `Producto.objects.con_stock()` y de las propiedades `estado`, `estado_tienda` y `estado_peluqueria`.

## 4. Reglas de negocio

Todas las reglas de movimientos están en `inventario/servicios.py` y se ejecutan dentro de una transacción con bloqueo de filas (`select_for_update`), de modo que dos personas operando a la vez no pueden dejar un saldo negativo.

- `registrar_movimiento(...)`: entrada, salida o traslado sobre un lote existente.
- `registrar_entrada_con_lote(...)`: crea el lote y su entrada en una sola operación (recepción de mercadería, saldo inicial).
- `corregir_movimiento(...)`: registra el movimiento inverso; un movimiento se corrige una sola vez y una corrección no se corrige.

Reglas que validan:

- Cantidad entera entre 1 y 999 999; destino obligatorio en entradas; origen en salidas; origen y destino distintos en traslados.
- Motivos permitidos por tipo (compra, saldo inicial, devolución, ajuste en entradas; venta, uso en salón, vencido, merma, taller/muestra, ajuste en salidas).
- **Merma:** observaciones obligatorias (hasta 300 caracteres).
- **No se vende** un lote vencido, que vence hoy o sin fecha de vencimiento.
- **Reintegro a una ubicación de venta** (p. ej. de Peluquería a Tienda): exige confirmar envase sellado y un lote vigente.
- Stock suficiente en la ubicación de origen.
- Ubicaciones inactivas no se pueden usar.

**Vencimientos** (`servicios_vencimientos.py`): `clasificar_vencimiento()` devuelve el tipo (`vencido`, `hoy`, `un_mes`, `tres_meses`, `cinco_meses`, `vigente`, `sin_fecha`) y los textos según los plazos guardados en `Parametro` (`dias_alerta_1/2/3`, por defecto 30/90/150). Los plazos se leen una vez por solicitud y se validan como `1 ≤ a < b < c ≤ 730`.

**Duplicados de productos** (`contenido.py`): dos productos son el mismo si coinciden la marca, el nombre (sin mayúsculas, tildes, símbolos ni el contenido escrito en el nombre) y el contenido (1000 g = 1 kg; si a uno no se le registró contenido, se tratan como posibles duplicados). Marcas y categorías se comparan por nombre normalizado.

**Mayúsculas:** nombre, subcategoría, formato, marca y categoría se guardan en mayúsculas desde los formularios y la importación.

## 5. Importación y reportes

- **Importación** (`importacion.py`): lee las hojas *Productos*, *Marcas* y *Lotes* de un `.xlsx` (máx. 5 MB). Modo **revisión** (se ejecuta todo y se revierte) y modo **importar**. Es idempotente: lo ya existente se omite y los lotes usan una clave derivada del contenido del archivo para no duplicar stock. Usa consultas en bloque para funcionar bien con una base remota.
- **Exportaciones** (`exportaciones.py`): Excel con encabezados, filtros y panel inmovilizado, o CSV (separador `;`, con BOM para que Excel respete las tildes). Los textos que empiezan con `=`, `+`, `-` o `@` se neutralizan para evitar inyección de fórmulas.
- **Orden del catálogo ya cargado:** `python manage.py normalizar_catalogo` (simulación) y `--aplicar`; ver [sección 9](#9-comandos-de-gestión).

## 6. Seguridad

- **Autenticación por correo y contraseña**; bloqueo de 15 minutos tras 5 intentos fallidos (`IntentoInicioSesion`). En producción, toda cuenta necesita un registro `Cuenta` activo con correo verificado; por eso la primera administradora se crea con `crear_administrador` y no con `createsuperuser`.
- **Sesiones:** cierre por inactividad a los 60 min (`SESSION_IDLE_MINUTES`) y a los 15 min para administradoras (`ADMIN_IDLE_MINUTES`). Cookies de sesión y CSRF solo por HTTPS fuera de desarrollo; redirección a HTTPS y reconocimiento del proxy de Render (`SECURE_PROXY_SSL_HEADER`).
- **Acceso:** `LoginRequiredMiddleware` exige sesión en todas las pantallas; cada vista valida permisos de Django (`permission_required`) y la gestión de usuarios exige rol Administrador (`administrador_required`).
- **Roles:** Administrador, Gestor Operativo, Operador, Auditor y Consulta, cada uno con un conjunto de permisos (ver el manual de usuario). Los permisos administrativos están protegidos y las cuentas Administrador no se editan desde el panel.
- **Bitácora:** registra altas, cambios, eliminaciones de productos y parámetros con valor anterior/nuevo, usuario e IP. Es inmutable (no se puede borrar ni editar).
- **Datos:** consultas con el ORM de Django (sin SQL armado a mano), plantillas con escape automático, imágenes validadas y reescaladas con Pillow, límites de tamaño en planillas e imágenes, y `SECRET_KEY` obligatoria fuera de desarrollo (sin clave, el sistema no arranca).
- **Secretos:** nunca van al repositorio. `.env` está en `.gitignore` y en `.dockerignore`; el servidor recibe sus valores como variables de entorno.

## 7. Configuración (variables de entorno)

| Variable | Obligatoria | Descripción |
|---|---|---|
| `SECRET_KEY` | Sí (fuera de desarrollo) | Clave secreta de Django. En Render la genera la plataforma. |
| `DEBUG` | No (por defecto `false`) | `true` solo en el computador de desarrollo. |
| `DATABASE_URL` | Sí | Cadena de conexión PostgreSQL (`postgresql://usuario:clave@host/base?sslmode=require`). |
| `ALLOWED_HOSTS` | En servidores propios | Dominios permitidos separados por coma. En Render se agrega solo el dominio asignado. |
| `CSRF_TRUSTED_ORIGINS` | Si usas dominio propio | Direcciones completas (`https://…`) separadas por coma. |
| `SESSION_IDLE_MINUTES` | No (60) | Inactividad antes de cerrar la sesión. |
| `ADMIN_IDLE_MINUTES` | No (15) | Lo mismo para cuentas Administrador. |
| `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | No | Correo saliente. Ver [Configuración de correo](CONFIGURACION_CORREO.md). |
| `PORT` | Solo Docker/hosting | Puerto del servidor (por defecto 8000). |

La plantilla comentada está en `.env.example`.

## 8. Ejecutar en un computador

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (en macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # y completa DATABASE_URL (y DEBUG=true para desarrollo)
python manage.py migrate
python manage.py crear_administrador --correo tu@correo.cl --nombre Tu --apellidos Apellido
python manage.py runserver
```

Con Docker: `docker compose up --build` (ver el [README](../README.md)).

### Pruebas automáticas

```bash
python manage.py test            # toda la suite
python manage.py test inventario # solo un módulo
```

La suite crea y destruye una base de datos de prueba propia, por lo que **no toca tus datos**. Cubre las reglas de movimientos, vencimientos, permisos y roles, inicio de sesión, importación, reportes, duplicados, vista móvil y los flujos principales. Las evidencias de ejecución están en `docs/evidencias/`. Debe correrse **antes de cada entrega**.

## 9. Comandos de gestión

| Comando | Para qué |
|---|---|
| `python manage.py migrate` | Aplica los cambios de la base de datos. Es seguro repetirlo. |
| `python manage.py crear_administrador --correo … --nombre … --apellidos …` | Crea una cuenta Administrador con correo verificado; pide la contraseña en pantalla. Úsalo para la primera cuenta en el servidor (apuntando `DATABASE_URL` a esa base). |
| `python manage.py normalizar_catalogo` | Muestra qué cambiaría para ordenar el catálogo (mayúsculas, contenido en unidad natural) y avisa posibles duplicados. Agrega `--aplicar` para guardar y `--quitar-contenido-del-nombre` para sacar "1KL", "90 G" de los nombres. No fusiona duplicados. |
| `python manage.py collectstatic` | Junta CSS e imágenes para WhiteNoise (lo hacen `build.sh` y el Dockerfile). |

## 10. Cómo extender

- **Nuevo módulo** (por ejemplo, talleres): crear una app (`python manage.py startapp talleres`), registrarla en `INSTALLED_APPS`, sumar su enlace al menú en `inventario/templates/inventario/base.html` condicionado por permiso, y agregar sus permisos a los roles desde *Gestión de usuarios*. Seguir el patrón de vistas con `permission_required`.
- **Nuevo parámetro:** crear la fila `Parametro` con una migración de datos y leerla con un servicio, como `obtener_umbrales()`.
- **Nuevo motivo de movimiento:** agregarlo a `Movimiento.Motivo` y a `MOTIVOS_ENTRADA` o `MOTIVOS_SALIDA`; las reglas de `servicios.py` lo validan por tipo.
- **Cambios en modelos:** `python manage.py makemigrations` y commitear el archivo de migración junto al código. Solo una persona debe ejecutar `migrate` sobre una base compartida.

## 11. Limitaciones conocidas

- Sin envío de correos en el uso normal: las cuentas las crea una administradora con contraseña inicial. El código de verificación por enlace existe, pero solo se usa desde el panel de Django (`/admin`).
- Plan gratuito de Render: el servicio se duerme tras un rato sin visitas y la primera carga tarda; Neon gratuito tiene límites de almacenamiento y de tiempo de recuperación. Ver [Guía de despliegue](GUIA_DESPLIEGUE.md).
- No incluye ventas con boleta, módulo de talleres, reservas, cierre mensual ni mermas como módulo propio (las mermas se registran como movimientos). Ver [Decisiones y alcance](DECISIONES_Y_ALCANCE.md).
- La verificación en navegador se hizo en Chrome (escritorio y simulación móvil) y parcialmente en Edge; no se probó en teléfonos reales.
