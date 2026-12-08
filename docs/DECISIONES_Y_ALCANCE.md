# Decisiones de diseño y alcance de la entrega

Registro de las decisiones tomadas con la Product Owner (Shaira) y de lo que queda dentro y fuera de esta entrega (10 de diciembre de 2026). Los requerimientos con ID (RF/RNF) provienen de la *Especificación de requerimientos* (v0.1, 7/11/2026).

## 1. Decisiones de negocio

| Tema | Decisión |
|---|---|
| Stock | No se guarda en el producto: se calcula desde los lotes por ubicación. Estados: *Agotado* (0), *Stock bajo* (bajo el mínimo), *Disponible*. |
| Stock mínimo | Separado por ubicación: uno para Tienda y otro para Peluquería, cada uno con su estado. Hay además un aviso general de stock. |
| Lote | "Lo que llegó con la misma etiqueta del fabricante". El identificador interno (`L-000001`) se asigna solo; el código del fabricante es recomendado pero no obligatorio (en el negocio no suele revisarse). Al recibir más unidades de un producto, el sistema ofrece sumarlas a un lote existente con igual código y vencimiento o crear uno nuevo. |
| Venta | No se vende un lote vencido, que vence hoy o sin fecha de vencimiento. |
| Peluquería | Uso interno separado de la venta. Volver a vender algo ya usado en peluquería exige confirmar envase sellado. |
| Devoluciones | Solo desde *Movimientos → Entrada* con motivo "Devolución". |
| Correcciones | Los movimientos no se editan ni borran; se corrigen con un movimiento inverso, una sola vez (RF12, RNF06). |
| Alertas de vencimiento | Plazos ajustables por administradoras (por defecto 30, 90 y 150 días). |
| Eliminar productos | Solo si no tienen lotes ni movimientos; en otro caso se desactivan (RN10). |
| Catálogo | Todo en mayúsculas; contenido normalizado (1000 g → 1 kg); detección de duplicados por marca + nombre + contenido; subcategoría libre. |
| Reportes | Sección propia en lugar de botones CSV sueltos; Excel y CSV. |
| Cuentas | La administradora crea las cuentas y define la contraseña inicial; el correo queda verificado. Principal administradora: Sandra. Roles: Administrador, Gestor Operativo, Operador, Auditor, Consulta. |
| Sesión | 60 minutos de inactividad; 15 para Administrador (configurables). |
| Carga inicial | Planilla Excel única (productos, marcas, lotes) con modo de revisión previo. |

## 2. Hito: ubicación "En terreno"

Estaba contemplada como tercera ubicación (productos fuera del local, p. ej. talleres o domicilio). Como el negocio hoy solo maneja Tienda y Peluquería, se **ocultó** (migración 0021: queda inactiva). No se borró: se puede reactivar desde la base de datos o el panel de administración cuando se necesite, sin perder historial.

## 3. Alcance entregado

Prioridad P1 de la especificación: catálogo (RF01–RF03), detalle por producto y lotes (RF04–RF06), entradas y salidas (RF07–RF08), destino a peluquería (RF09), vencimientos (RF10), historial (RF11), correcciones (RF12), autenticación y permisos (RF13–RF14) y exportación (RF15), con los requisitos transversales de integridad, acceso, uso móvil, trazabilidad y reproducibilidad. Añadidos sobre lo pedido: importación por planilla, parámetros de alerta, detección de duplicados, reportes, respaldo documentado y comando de creación de administradora.

La verificación de cada punto está en la bitácora (`BITACORA_DE_AVANCES.md`) y en `docs/evidencias/`. Sandra debe validar el comportamiento en terreno antes de considerarlo aceptado por el negocio.

## 4. Fuera de alcance de esta entrega

| Elemento | Situación |
|---|---|
| Agenda y reservas (RF16–RF17) | No implementado (P2 de la especificación). |
| Clientes, ventas con referencia documental, ofertas y exportación de clientes (RF18–RF22) | No implementado (P3, candidatos sujetos a decisión). |
| Talleres | Pendiente de definición con Sandra. |
| Mermas como módulo, cierre mensual, equipamiento | No implementados; las mermas se registran como movimientos de salida con observación obligatoria. |
| Boleta/factura, pagos en línea, integración SII | Excluidos desde la especificación. |
| Página web con catálogo | Existe una página de terceros (catálogo y botón de WhatsApp) no conectada al inventario. |
| Correo automático | Documentado, no activado (ver [Configuración de correo](CONFIGURACION_CORREO.md)). |
| Docker | Archivos incluidos; la imagen **no se pudo construir** en el entorno de desarrollo (sin Docker). Los pasos equivalentes sí se verificaron. |
| Pruebas en teléfonos reales | Solo simulación móvil en Chrome y revisión parcial en Edge. |

## 5. Preguntas abiertas

- Si una administradora debe confirmar el correo al editar una cuenta o basta el cambio directo.
- Si Sandra quiere conservar el plan gratuito de Render (con suspensión por inactividad) o pasar a uno de pago.
- Alcance y plazos de talleres y reservas para una siguiente etapa.
- Medición de rendimiento (RNF04): línea base 1,27 s con 5.000 productos/lotes en la consulta de inventario; falta medirla en producción.
