# Bitácora de avances: Sistema de inventario Riza tus Rizos

Cada entrada deja constancia de qué se hizo, por qué, qué requisito cubre, qué archivos cambiaron y qué prueba lo respalda. Sirve de evidencia para subir a Taiga. Los códigos RF y RNF son los del informe de levantamiento de requerimientos.

---

## Día 1: lunes 7 de diciembre de 2026

### A1. Línea base antes de cambiar nada
- **Qué:** se levantó el proyecto con una base PostgreSQL de prueba y se ejecutó la suite existente: 112 pruebas, 9 fallaban (3 de ellas por reglas que ya no aplican, como desactivar un producto cuando su stock llega a cero).
- **Evidencia:** `docs/evidencias/2026-12-07_linea_base_fallos_antes_de_cambiar.txt`.

### A2. Seguridad y configuración (RNF02, RNF07)
- **Qué:** la `SECRET_KEY` ya no tiene valor de respaldo escrito en el código; si falta fuera de desarrollo, el sistema no arranca. El tiempo de inactividad de la sesión pasa a ser configurable (`SESSION_IDLE_MINUTES`, 60 por defecto) y la pantalla usa el mismo valor. La exportación a CSV neutraliza las celdas que empiezan con `=`, `+`, `-` o `@` para evitar inyección de fórmulas en Excel (hallazgo confirmado en el informe de pruebas).
- **Archivos:** `config/settings.py`, `inventario/context_processors.py`, `inventario/views.py`, `inventario/templates/inventario/base.html`, `.env.example`.
- **Pruebas:** `inventario/test_seguridad.py` (4 pruebas), `cuentas/tests.py` (prueba de sesión ajustada).

### A3. Nuevo núcleo del inventario (RF03, RF05 a RF12, RNF01, RNF06)
- **Qué:** el saldo ya no se guarda dentro del producto ni del lote. Ahora existe:
  - **Sede** y **Ubicación** (tipo venta o uso interno). Hoy: sede Principal con Tienda, Peluquería y En terreno.
  - **Saldo por lote y ubicación**, que nunca puede ser negativo (restricción en la base de datos).
  - **Movimiento**: un solo libro de entradas, salidas y traslados que no se edita ni se borra. Un error se corrige con otro movimiento que lo referencia.
  - El stock y el estado del producto se **calculan** a partir de los saldos.
- **Cómo se protege la consistencia:** cada operación guarda el movimiento y cambia los saldos en una sola transacción, con bloqueo de filas en orden fijo. Repetir el mismo envío no duplica el efecto (clave de idempotencia). Borrar un lote o producto con historial está bloqueado.
- **Archivos:** `inventario/models.py`, `inventario/servicios.py` (nuevo), `inventario/forms.py`, `inventario/views.py`, `inventario/admin.py`, plantillas de movimientos, lotes, historial e inventario.
- **Pruebas:** 10 + 5 − 4 = 11; salida mayor al saldo rechazada sin cambios; cantidades inválidas; lote de otro producto; envío repetido; dos salidas simultáneas de 6 con saldo 10 (una se rechaza, saldo final 4); saldos coinciden con la suma de movimientos. `inventario/tests.py`.

### A4. Migración de los datos que ya existían (RNF01, RNF05)
- **Qué:** tres migraciones nuevas (0018, 0019, 0020) convierten el modelo anterior al nuevo sin perder información: los lotes pasan a tener número interno (`L-000001`) y su identificador anterior queda como código del fabricante; cada existencia se convierte en saldo; las entradas y salidas antiguas pasan al libro de movimientos; si las existencias de un lote no coincidían con sus movimientos, se registra la diferencia como "saldo inicial" para que todo cuadre. Los permisos de roles se trasladan al modelo nuevo.
- **Evidencia:** `docs/evidencias/2026-12-07_migracion_datos_ejemplo.txt` (base de ejemplo: lotes con 10, 4 y 5 unidades, todos cuadran).

### A5. Códigos automáticos (RF03, RF07)
- **Qué:** nueva tabla de **Marcas** con código de tres letras generado solo (cuatro si choca). El **SKU** del producto es el código de la marca más un correlativo (`ETN-001`; `GEN-001` si no tiene marca), no se reutiliza y no distingue mayúsculas. El **número de lote** es automático. Hay un campo opcional de código de barras para el futuro lector. Botón "Añadir marca" en el formulario de producto.
- **Pruebas:** `inventario/tests.py`, clase `CodigosAutomaticosTests`.

### A6. Alertas de vencimiento a 150, 90 y 30 días (RF13, RF14)
- **Qué:** se agregó el aviso de 30 días. La lista por defecto muestra las alertas activas y los lotes sin fecha de vencimiento; los lotes vigentes se ven con el filtro "Todos". Solo se consideran lotes con unidades. Cada fila trae los botones "Evaluar traslado a Peluquería" y "Registrar merma", que abren el formulario ya completado. El sistema nunca registra una merma por sí solo. Un lote vencido, que vence hoy o sin fecha no se puede vender.
- **Hallazgo del informe de pruebas resuelto:** los lotes con más de 5 meses ya no desaparecen sin explicación (aparecen con el filtro "Todos los lotes con stock").
- **Pruebas:** `inventario/test_vencimientos.py`.

### A7. Traslados y correcciones (RF10, RF11)
- **Qué:** nuevo tipo de movimiento "Traslado" entre ubicaciones. Volver de Peluquería a una ubicación de venta exige confirmar que el envase está sellado y sin uso. Desde el historial, el botón "Corregir" registra el movimiento contrario y no se puede repetir.
- **Pruebas:** `inventario/tests.py`.

### A8. Otras correcciones sacadas del informe de pruebas
- El listado de productos mostraba solo 10; ahora pagina de a 25.
- Los códigos de producto ya no admiten duplicados por mayúsculas y minúsculas (restricción en la base de datos).
- Archivar un producto ya no depende de su stock.

### A9. Preparación para un despliegue nuevo (RNF07)
- **Qué:** se agregó `SECURE_PROXY_SSL_HEADER` y `CSRF_TRUSTED_ORIGINS` para que el sistema funcione detrás del proxy de Render (sin esto, la redirección a HTTPS entra en un bucle y los formularios pueden ser rechazados), `build.sh` con los comandos de construcción y `render.yaml` con el plano del servicio.
- **Comprobación:** con `DEBUG=false` y la cabecera del proxy, `/login/` responde 200; sin ella redirige a HTTPS, como corresponde.
- **Archivos:** `config/settings.py`, `build.sh`, `render.yaml`.

### A10. Ajustes de la revisión del 7 de diciembre (18 observaciones de la Product Owner)
- **Alta rápida** de categoría y marca dentro del desplegable de Nuevo Producto (opción "➕ Añadir…" con botón de color propio); se quitó el botón suelto "+ Nueva Categoría" de Productos.
- **Stock inicial opcional** al crear un producto (genera su primer lote y un movimiento "Saldo inicial"). En "Registrar mercadería" el desplegable de producto incluye "➕ Nuevo producto…" y al terminar vuelve al formulario con el producto elegido.
- **Nombres normalizados**: categorías, marcas y productos se comparan sin tildes, mayúsculas ni símbolos, para evitar duplicados por errores de formato (el nombre se guarda tal cual, sin cambios en la base de datos).
- **Validaciones**: precio, stock mínimo y contenido neto no admiten negativos (también en el servidor).
- **Motivos de entrada** explicados bajo el campo (Compra, Devolución/reintegración, Saldo inicial).
- **Registrar movimiento** rediseñado (columnas, mismos estilos que los otros formularios, colores por tema); botón "Consultar historial completo" con color de cada tema.
- **Alertas**: encabezado con la fecha calculada cada día y texto de ayuda reescrito en lenguaje cotidiano.
- **"En terreno"** queda oculta hasta que exista el módulo de talleres (migración 0021).
- **Gestión de usuarios**: contraseña inicial al crear usuario (el usuario puede ingresar de inmediato), mensaje claro cuando el nombre de usuario ya existe, "Solo lectura" pasa a "Cuenta protegida", botón de Gestión de usuarios con color, exportación de la Bitácora a CSV, módulos de permisos con nombres claros y sin tablas internas.
- **Botón "Volver"** en las pantallas secundarias de inventario y administración.
- **Pruebas:** `inventario/test_revision_0712.py` (13 pruebas nuevas). Total 161; quedan solo las 3 fallas previas de cuentas (`docs/evidencias/2026-12-07_pruebas_lote2.txt`).

### A11. Devoluciones, lenguaje de administración, importación y correcciones
- **Devolución / reintegración** sale de "Registrar mercadería" y queda solo en Movimientos → Entrada, sobre el lote original (así no se crean lotes falsos con fecha desconocida).
- **Gestión de usuarios**: textos reescritos en lenguaje cotidiano y una tarjeta "¿Qué puede hacer cada rol?". "Solo lectura" de grupos pasa a "Grupo protegido".
- **Importar desde Excel** (Productos → "Importar desde Excel"): revisa sin guardar y luego confirma; es idempotente (repetir no duplica) y todo-o-nada si hay errores. Probado con la planilla real: 99 productos sin errores. Archivos: `inventario/importacion.py`, `inventario/test_importacion.py`.
- **Error corregido en Bitácora**: filtrar por rol fallaba en PostgreSQL (comparaba texto con número). Con esto, las 3 fallas previas quedaron resueltas (dos eran este error; la tercera, una prueba con nombres de rol antiguos).
- **Hito para la documentación final:** la ubicación "En terreno" se creó para talleres fuera del salón y se ocultó hasta que exista ese módulo.
- **Decisión de correo (para el manual técnico):** sin servicio de correo contratado, el administrador crea la cuenta con contraseña y queda con correo confirmado. Para activar verificación y recuperación se necesita un servicio (por ejemplo Brevo) y un dominio verificado, y completar las variables `EMAIL_*`.
- **Pruebas:** todas las pruebas pasan (ver `docs/evidencias/2026-12-07_pruebas_lote2.txt`).

### A12. Segunda revisión del 7 de diciembre (noche)
- **Roles:** la explicación de cada rol pasó a un cuadro emergente (al pasar el cursor, con el teclado o al tocar) junto al nombre del rol; se eliminó la tarjeta larga.
- **Alertas:** aviso reducido a una frase.
- **Movimientos:** el formulario ya no está en la pantalla principal; se abre con el botón "+ Registrar movimiento" en una vista propia (`/movimientos/nuevo/`). La pantalla principal muestra los últimos 25 movimientos con **fecha y hora** y **responsable**.
- **Importar desde Excel:** faltaba declarar `openpyxl` en `requirements.txt` (se agregó). Quien actualice el proyecto debe ejecutar `pip install -r requirements.txt`.
- **Pruebas:** 167, todas correctas.

### A13. Tercera revisión del 7 de diciembre (noche)
- **Importación de Excel:** se rehízo para que sea rápida (lee los datos existentes una sola vez y guarda los productos en bloque; una carga repetida usa 7 consultas). Antes hacía cientos de consultas y, contra la base remota, quedaba cargando sin terminar; al volver a pulsar chocaba con la marca recién creada. Ahora usa también los códigos de marca de la hoja "Marcas", muestra "Procesando…", bloquea los botones mientras trabaja y traduce un conflicto de datos a un mensaje claro.
- **Nuevo producto:** los cuadros de añadir marca y categoría solo aparecen al elegir "➕ Añadir…" (se corrigió un estilo que los dejaba siempre visibles) y su botón usa el color del tema. El stock inicial queda oculto tras la pregunta "¿Quieres agregar unidades ahora?".
- **Inicio:** botones suaves por tema (claro y oscuro; cálido y botánico conservan su paleta).
- **Logo en modo oscuro:** variante con el cabello en blanco (`logo-oscuro.png`).
- **Stock mínimo** (aclaración): define cuándo un producto pasa a estado "Stock bajo" (total de unidades menor que el mínimo).

### A14. Flujo de inventario: formulario de movimientos
- **Causa del "no carga":** los selectores de producto y lote estaban ocultos (reemplazados por buscadores) pero marcados como obligatorios; el navegador bloqueaba el envío sin mostrar ningún mensaje. Ahora el formulario valida con mensajes visibles ("Falta completar: …") y el servidor mantiene sus propias validaciones.
- **Motivo:** en un traslado el motivo se asigna solo y el campo se oculta; en entrada y salida solo se listan los motivos que corresponden, sin títulos repetidos.
- **Origen y destino:** según el tipo solo se muestran los campos que aplican; el origen lista únicamente las ubicaciones con unidades del lote elegido (con la cantidad disponible); en un traslado, origen y destino se bloquean entre sí y, cuando hay una sola opción posible, se eligen solas. La confirmación de envase sellado aparece solo al pasar de Peluquería a una ubicación de venta.
- **Inventario:** cada lista (general, tienda y peluquería) muestra 15 productos por página, con paginación independiente.
- **Registrar mercadería:** textos de ayuda con títulos en negrita; se quitó la frase sobre devoluciones.
- **Comprobación:** además de las pruebas automáticas, se probó el formulario en un navegador real (Chrome automatizado) con datos de ejemplo.

### A15. Stock mínimo por ubicación, estados con color y aviso general
- **Dos mínimos por producto:** "Stock mínimo en tienda" y "Stock mínimo en peluquería" (0 = sin aviso para la peluquería). La planilla de importación tiene la columna opcional `stock_minimo_peluqueria` (migración 0022).
- **Estado por lista:** Tienda y Peluquería calculan su estado con su propia cantidad y su propio mínimo; el General usa el total contra la suma de ambos mínimos. "Sin stock" pasa a llamarse "Agotado".
- **Qué productos aparecen en cada lista:** los que tienen unidades ahí hoy y los que alguna vez las tuvieron (así se ve cuándo algo se agotó). Un producto que solo se ha manejado en Peluquería no aparece en Tienda.
- **Colores:** agotado (rojo), stock bajo (amarillo) y disponible (verde), suaves y translúcidos, válidos en los cuatro temas.
- **Aviso general** en la parte superior de Inicio, Inventario y Productos: "Hay productos que requieren reposición: X con stock bajo y Y agotados", con enlace al inventario. Solo cuenta productos que ya tuvieron stock en esa ubicación.
- **Pruebas:** 173 correctas.

### A16. Ficha de producto y reportes descargables
- **Campos nuevos en Producto** (tomados del documento "Productos comercializados"): descripción, beneficios, modo de uso, composición (ingredientes), ideal para, características e imagen. Todos opcionales (migración 0023).
- **Imagen:** se valida (JPG, PNG o WebP, hasta 5 MB), se reduce a 900 px y se guarda en la propia base de datos; así funciona igual en cualquier hosting y no depende de un servicio de archivos. Las listas no cargan los bytes de la imagen.
- **Ficha del producto** (botón "Ver ficha"): imagen, existencias por ubicación, descripción, beneficios, modo de uso, composición y lotes.
- **Reportes** en Excel (.xlsx) o CSV: catálogo de productos, inventario (respeta los filtros de pantalla) y lotes. Protegidos contra inyección de fórmulas y con el permiso de ver correspondiente.
- **Importación:** la planilla acepta además las columnas opcionales de la ficha.
- **Pruebas:** 177 correctas. Requiere `pip install -r requirements.txt` (se agregó Pillow).

### Resultado de la ejecución al cierre del día
- **inventario:** 63 pruebas, todas correctas (`docs/evidencias/2026-12-07_pruebas_inventario.txt`).
- **cuentas:** 85 pruebas, 82 correctas y 3 con falla que ya existían antes de los cambios (dos de Bitácora y una de creación de rol). Están pendientes y no fueron modificadas hoy.
- **Pendiente de portar:** `inventario/pruebas_funcionales.py` (módulo del informe de pruebas) usa el modelo anterior y debe actualizarse.

### Qué sigue (martes 8 y miércoles 9)
Parámetros configurables de alertas y menú de módulos activos, uso de la Bitácora desde el inventario, importación de la planilla inicial, exportación a XLSX, vista móvil, README con Docker, manuales, ensayo completo.

## A17 — Parámetros de alertas de vencimiento (7/12/2026)
- Nuevo modelo `Parametro` (migración 0024) con los plazos de aviso: 30, 90 y 150 días por defecto.
- Nueva pantalla "Parámetros del sistema" (solo administradoras), accesible desde Gestión de usuarios. Valida que los plazos vayan de menor a mayor y registra el cambio en la Bitácora (acción "Actualizar parámetros").
- Las alertas, el inicio, el inventario y los lotes usan los plazos configurados; los textos se generan según los días (por defecto quedan idénticos a los anteriores).
- Pruebas: 181 en total, todas OK (evidencia: `docs/evidencias/2026-12-07_pruebas_parametros.txt`).
- Menú de módulos: no requiere cambios por ahora; el menú lateral solo muestra los módulos construidos. Talleres se agregará cuando se defina con Sandra.

## A18 — Catálogo ordenado: mayúsculas, contenido, subcategoría y reportes (8/12/2026)
- Aclaración de Parámetros: el sistema emite los tres avisos (30, 90 y 150 días por defecto); los textos del formulario se reescribieron para que no parezca un orden de prioridades.
- Nombres, marcas, categorías, subcategorías y formatos se guardan en MAYÚSCULAS (formulario e importación de Excel).
- Contenido normalizado: 1000 g se guarda como 1 kg (y 1500 ml como 1,5 l). Detección de duplicados por nombre + marca + contenido, ignorando mayúsculas, tildes, unidades equivalentes y el contenido escrito dentro del nombre ("… 1KL").
- Nuevo campo Subcategoría (migración 0025) con filtro en Productos e Inventario.
- Columnas Categoría y Contenido (ej. "300 ml (envase)") en los tres inventarios; en Productos la columna Unidad pasó a Contenido.
- Activar/desactivar productos con una casilla en el listado (mismos mensajes).
- Nueva sección Reportes en el menú (Excel y CSV de catálogo, inventario, lotes; CSV de historial y bitácora). Se retiraron los botones CSV de las listas.
- Comando `python manage.py normalizar_catalogo` (simulación por defecto; `--aplicar` guarda; `--quitar-contenido-del-nombre`) para ordenar datos ya cargados y avisar posibles duplicados.
- Planilla de carga inicial depurada: nombres sin contenido, en mayúsculas, columna subcategoria; revisión sin errores (99 productos, 0 duplicados).
- Pruebas: 192 en total, todas OK.

## A19 — Flujo de ingreso de mercadería y movimientos (8/12/2026)
- Decisión (Shaira): un lote es "lo que llegó con una misma etiqueta del fabricante". Los fabricantes etiquetan cada tanda; Sandra no suele revisarlo, por eso el sistema lo comprueba por ella.
- Registrar mercadería: si el producto ya tiene un lote con el mismo código de fabricante y el mismo vencimiento, el sistema pregunta si se suma a ese lote o se crea uno nuevo. El código del fabricante pasó de "opcional" a "recomendado" con una explicación.
- Movimientos: en Salida y Traslado solo aparecen productos y lotes con unidades disponibles; en Entrada, productos que ya tienen lotes. Si el producto tiene un solo lote posible se elige solo. Cuando no hay opciones, el mensaje lleva a Registrar mercadería.
- Eliminar producto: solo si no tiene lotes ni movimientos (botón en la edición, con confirmación, permiso `delete_producto` y registro en la Bitácora). Con historial se explica que corresponde desactivarlo.
- Inventarios: nueva columna Lotes (cantidad y vencimiento más próximo, por inventario general, tienda y peluquería) y el nombre del producto abre su ficha.
- Pruebas: ver evidencia `docs/evidencias/2026-12-08_pruebas_flujo_lotes.txt`; verificación manual en navegador del formulario de Movimientos y de la pregunta de lote repetido.

## A20 — Vista móvil (8/12/2026)
- Revisión con navegador a 390 px de 15 pantallas (inicio, inventario, productos, formularios, lotes, movimientos, alertas, reportes, parámetros, importación): ninguna se desborda horizontalmente.
- Tablas: en pantallas angostas cada fila se muestra como una tarjeta con el título de cada columna (script en la plantilla base, sin cambiar cada pantalla).
- Filtros y botones de filtro ocupan todo el ancho en móvil; los reportes también.
- Textos en inglés corregidos: Django 6.1 trae "- Select an option -" sin traducir; los selectores de marca, categoría, unidad, producto y ubicaciones usan textos propios en español.
- Menú lateral con botón de apertura verificado en móvil.
- Pruebas: 201 en total, todas OK (evidencia: `docs/evidencias/2026-12-08_pruebas_vista_movil.txt`).

## A21 — Ensayo de punta a punta y corrección de un error de stock (8/12/2026)
- Ensayo en navegador sobre una base limpia: inicio de sesión, revisión e importación de la planilla (99 productos, reimportación sin duplicar), producto nuevo con 1000 g convertido a 1 kg y en mayúsculas, rechazo de duplicado escrito distinto, mercadería (lote nuevo, mismo lote sumado, otro lote en peluquería), venta, traslado, merma con y sin observación, corrección de un movimiento, alertas, panel, reportes (6 descargas), activar/desactivar con casilla, eliminar producto con y sin historial y cambio de parámetros. Evidencia: `docs/evidencias/ensayo_2026-12-08/` (registro y capturas).
- Error encontrado y corregido: la búsqueda del Inventario por lote duplicaba el stock de productos con varios lotes (y también el reporte de inventario filtrado). Ahora usa una subconsulta; prueba automática agregada.
- Pruebas: ver `docs/evidencias/2026-12-08_pruebas_ensayo.txt`.

## A22 — Ajuste móvil de la columna Acciones (8/12/2026)
- Reporte de Shaira (Edge, herramientas de desarrollo, ancho menor a 408 px): los botones "Ver ficha" y "Editar" se salían de la tarjeta. Causa: un estilo en línea impedía que se acomodaran en varias líneas. Corregido; verificado en 320, 360, 390 y 408 px en las listas de productos, lotes, inventario, movimientos, alertas e historial (ningún elemento sale de su tarjeta).

## A23 — Documentación y herramientas de entrega (8/12/2026)
- Documentos nuevos: Manual de usuario (con 21 capturas), Manual técnico, Guía de despliegue (Neon + Render, Docker como alternativa), Respaldos y restauración, Configuración de correo (Brevo, futura), Decisiones y alcance (incluye el hito de la ubicación "En terreno" oculta por la migración 0021) y README reescrito.
- Comando `crear_administrador`: crea la primera cuenta Administrador con correo verificado, pidiendo la contraseña en pantalla (necesario en producción, donde `createsuperuser` no sirve). Pruebas automáticas agregadas.
- Cierre de sesión de administradoras configurable (`ADMIN_IDLE_MINUTES`, por defecto 15).
- Docker: `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh`, `.dockerignore`. La imagen no pudo construirse en el entorno de desarrollo (sin Docker); los pasos equivalentes se verificaron por separado.
- Respaldo y restauración con `pg_dump`/`pg_restore` probados: la base restaurada coincide con la original y el stock calculado es el mismo.
- Pruebas: 204 en total, todas OK (evidencia: `docs/evidencias/2026-12-08_pruebas_documentacion.txt`). Sin migraciones nuevas.
