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

### Resultado de la ejecución al cierre del día
- **inventario:** 63 pruebas, todas correctas (`docs/evidencias/2026-12-07_pruebas_inventario.txt`).
- **cuentas:** 85 pruebas, 82 correctas y 3 con falla que ya existían antes de los cambios (dos de Bitácora y una de creación de rol). Están pendientes y no fueron modificadas hoy.
- **Pendiente de portar:** `inventario/pruebas_funcionales.py` (módulo del informe de pruebas) usa el modelo anterior y debe actualizarse.

### Qué sigue (martes 8 y miércoles 9)
Parámetros configurables de alertas y menú de módulos activos, uso de la Bitácora desde el inventario, importación de la planilla inicial, exportación a XLSX, vista móvil, README con Docker, manuales, ensayo completo.
