# Manual de usuario · Riza tus Rizos · Sistema de inventario

Este manual explica, paso a paso y sin términos técnicos, cómo usar el sistema día a día. Está pensado para Sandra y para quien ella designe como administradora. Las imágenes son del sistema real con datos de ejemplo.

**Contenido**

1. [Qué es y para qué sirve](#1-qué-es-y-para-qué-sirve)
2. [Entrar y moverse por el sistema](#2-entrar-y-moverse-por-el-sistema)
3. [Cuatro ideas que conviene tener claras](#3-cuatro-ideas-que-conviene-tener-claras)
4. [Cargar el catálogo por primera vez](#4-cargar-el-catálogo-por-primera-vez)
5. [Productos](#5-productos)
6. [Cuando llega mercadería](#6-cuando-llega-mercadería)
7. [Vender, trasladar, registrar mermas y devoluciones](#7-vender-trasladar-registrar-mermas-y-devoluciones)
8. [Consultar el inventario](#8-consultar-el-inventario)
9. [Alertas de vencimiento](#9-alertas-de-vencimiento)
10. [Reportes](#10-reportes)
11. [Administración: personas, roles y bitácora](#11-administración-personas-roles-y-bitácora)
12. [Usar el sistema en el celular](#12-usar-el-sistema-en-el-celular)
13. [Si algo no sale: mensajes frecuentes](#13-si-algo-no-sale-mensajes-frecuentes)
14. [Glosario](#14-glosario)

---

## 1. Qué es y para qué sirve

El sistema lleva el inventario de **Riza tus Rizos**: qué productos hay, cuántas unidades, en qué lote, cuándo vencen y dónde están (tienda o peluquería). Cada entrada, venta, traslado o merma queda registrada con quién la hizo y cuándo, por lo que siempre se puede revisar qué pasó con un producto.

Lo que **no** hace (por ahora): ventas con boleta, cobro, página web para clientes ni talleres. Está pensado para controlar la mercadería.

## 2. Entrar y moverse por el sistema

![Pantalla de ingreso](manual/img/01_login.png)

- Ingresa con tu **correo** y tu **contraseña**. Si te equivocas 5 veces seguidas, la cuenta se bloquea 15 minutos por seguridad.
- La sesión se cierra sola por inactividad: tras **60 minutos** sin usarla para la mayoría de los roles, y tras **15 minutos** para las cuentas **Administrador** (por seguridad). Basta volver a ingresar.
- Para salir, usa **Cerrar sesión** (abajo a la izquierda).
- El botón **Modo oscuro** (arriba a la derecha) cambia el aspecto de las pantallas. Se recuerda en tu computador.

![Panel principal](manual/img/02_panel.png)

El **menú de la izquierda** lleva a cada sección. Solo ves las que tu rol permite:

| Sección | Para qué sirve |
|---|---|
| Inicio | Resumen: productos, stock, alertas y vencimientos cercanos. |
| Inventario | Cuánto hay de cada producto, en general, en tienda y en peluquería. |
| Productos | El catálogo: crear, editar, activar o desactivar productos. |
| Lotes | Cada tanda de mercadería con su vencimiento. Aquí se registra lo que llega. |
| Movimientos | Entradas, salidas y traslados. Historial completo. |
| Alertas de Vencimiento | Lotes vencidos, por vencer o sin fecha. |
| Reportes | Descarga de información en Excel o CSV. |
| Gestión de usuarios | Solo administradoras: personas, roles, parámetros y bitácora. |

Si aparece una franja roja arriba que dice **"Hay productos que requieren reposición"**, significa que hay productos agotados o con poco stock. El enlace **Ver inventario** te lleva a revisarlos.

## 3. Cuatro ideas que conviene tener claras

**Producto.** Es la ficha de algo que vendes: nombre, marca, categoría, contenido (por ejemplo "300 ml (envase)"), precio, descripción, etc. Un mismo producto en otro tamaño es otro producto.

**Lote.** Es lo que llegó **junto y con la misma etiqueta del fabricante**. Cada envase trae un código de lote y una fecha de vencimiento. El sistema le pone a cada lote un número propio (L-000001, L-000002…). El lote importa porque dos unidades del mismo producto pueden vencer en fechas distintas.

> **Importante:** escribe siempre el *código del fabricante* cuando registres mercadería. Con ese código el sistema reconoce si lo que llegó es del mismo lote de antes, y sirve para ubicar un producto si el fabricante pide retirarlo.

**Ubicación.** Hay dos: **Tienda** (lo que se vende) y **Peluquería** (lo que se usa en el salón). Una unidad está siempre en una de las dos. Para pasarla de una a otra se hace un **traslado**.

**Movimiento.** Todo cambio de stock es un movimiento: *entrada* (suma), *salida* (resta) o *traslado* (cambia de lugar). **Nada se borra ni se edita**: si te equivocas, se *corrige*, y la corrección queda registrada como otro movimiento. Así el historial siempre es confiable.

El **stock nunca se escribe a mano**: el sistema lo calcula sumando los movimientos.

## 4. Cargar el catálogo por primera vez

Si ya tienes una planilla con tus productos, puedes cargarlos todos de una vez.

![Importar desde Excel](manual/img/18_importar_planilla.png)

1. Ve a **Productos → Importar desde Excel**.
2. Elige la planilla (archivo `.xlsx`, hasta 5 MB). Usa la *Plantilla carga inicial productos* que viene con el proyecto: tiene una hoja *Productos*, una *Marcas* y una *Lotes* (opcional, para cargar el stock que ya tienes).
3. Pulsa **1. Revisar (no guarda)**. El sistema te dice cuántos productos nuevos hay, cuáles ya existían y si hay errores (con el número de fila).
4. Si todo está bien, vuelve a elegir el archivo y pulsa **2. Importar**.

Reglas útiles:

- Los nombres, marcas y categorías se guardan en **MAYÚSCULAS**.
- El **contenido** (300 ml, 1 kg) va en sus columnas, no dentro del nombre. Si escribes 1000 g, el sistema lo guarda como 1 kg.
- Si importas dos veces la misma planilla, **no se duplica nada**: lo que ya existe se omite.
- La columna *subcategoria* es opcional.

## 5. Productos

![Listado de productos](manual/img/04_productos.png)

En **Productos** ves el catálogo. Puedes buscar por código, nombre, marca o categoría y filtrar por categoría, subcategoría, estado de stock o activos/inactivos. El nombre abre la **ficha** del producto.

La columna **Activo** es una casilla: al desmarcarla el producto se desactiva (deja de aparecer en inventarios y movimientos, pero conserva su historial); al marcarla se activa de nuevo. El sistema muestra un aviso cada vez.

### Crear un producto

![Formulario de producto nuevo](manual/img/05_producto_nuevo.png)

1. **Productos → + Nuevo Producto**.
2. Completa nombre, marca, categoría y contenido. Si la marca o la categoría no existen, elige la opción **➕ Nuevo…** de la lista y créala sin salir de la pantalla.
3. **Stock mínimo en tienda / en peluquería:** cuando las unidades bajen de ese número, el producto aparece como *Stock bajo*. En peluquería, 0 significa "no avisar".
4. Si ya tienes unidades de este producto, marca **¿Quieres agregar unidades ahora?** e indica cantidad, ubicación y, si lo sabes, el vencimiento: se crea su primer lote.
5. Los datos de la ficha (descripción, beneficios, modo de uso, composición, ideal para, características e imagen) son opcionales.
6. **Guardar.** El código (SKU) se genera solo.

Si el producto ya existe (aunque lo escribas distinto: otra mayúscula, "1000 g" en lugar de "1 kg", o con el contenido en el nombre), el sistema lo detecta y no te deja duplicarlo.

![Ficha de producto](manual/img/06_ficha.png)

### Editar o eliminar

- **Editar:** botón *Editar* en el listado o en la ficha.
- **Eliminar:** solo es posible si el producto **no tiene lotes ni movimientos** (por ejemplo, uno creado por error). Aparece el botón *Eliminar producto* al editarlo, con confirmación. Si tiene historial, no se puede eliminar para no perder la trazabilidad: **desactívalo** con la casilla.

## 6. Cuando llega mercadería

![Registrar mercadería](manual/img/07_registrar_mercaderia.png)

1. Ve a **Lotes → + Registrar mercadería** (o desde la ficha del producto).
2. Elige el **producto**, la **ubicación de destino** (normalmente Tienda), la **cantidad recibida**, el **vencimiento** y el **código del fabricante** tal como aparece en el envase.
3. **Motivo:** *Compra* para mercadería nueva de un proveedor; *Saldo inicial* para lo que ya tenías antes de usar el sistema.
4. **Guardar Lote.**

**Si ya existe un lote igual:** cuando el producto ya tiene un lote con el mismo código de fabricante y la misma fecha de vencimiento, el sistema pregunta: *Sumar al lote L-00000X* o *Crear un lote nuevo igualmente*. Lo normal es **sumar**. Si el código o la fecha son distintos, se crea un lote nuevo sin preguntar.

![Lotes](manual/img/08_lotes.png)

## 7. Vender, trasladar, registrar mermas y devoluciones

Todo esto se hace en **Movimientos → + Registrar movimiento**.

![Registrar movimiento](manual/img/09_movimiento_nuevo.png)

Elige primero el **tipo**. El formulario muestra solo los productos y lotes que tienen sentido: en *Salida* y *Traslado*, los que tienen unidades; en *Entrada*, los que ya tienen lotes. Si un producto tiene un solo lote posible, se elige solo. Si no encuentras el producto, el propio formulario te indica que primero hay que **Registrar mercadería**.

| Quiero… | Tipo | Motivo | Qué completar |
|---|---|---|---|
| Registrar una venta | Salida | Venta | Producto, lote, cantidad, origen (Tienda) |
| Usar producto en el salón | Salida | Uso en salón | Igual, normalmente desde Peluquería |
| Dar de baja un producto vencido | Salida | Vencido | Producto, lote, cantidad, origen |
| Registrar una pérdida o rotura | Salida | Merma | Igual, **más las observaciones** (obligatorias) |
| Muestra o taller | Salida | Taller o muestra | Producto, lote, cantidad, origen |
| Pasar de Tienda a Peluquería (o al revés) | Traslado | (automático) | Producto, lote, cantidad, origen y destino |
| Un cliente devuelve un producto | Entrada | Devolución / reintegración | Producto, lote original, cantidad, destino |
| Corregir un conteo | Entrada o Salida | Ajuste de inventario | Producto, lote, cantidad |

Reglas que el sistema aplica por ti:

- **No se puede vender** un lote vencido, que vence hoy o que no tiene fecha de vencimiento conocida. Para esos lotes, usa *Uso en salón*, un traslado a Peluquería o registra la merma.
- No se puede sacar más de lo que hay en esa ubicación (*"Stock insuficiente en Tienda"*).
- Al **devolver a Tienda** un producto que estaba en Peluquería, debes confirmar que el **envase está sellado y sin uso**.
- La merma exige explicar qué pasó (hasta 300 caracteres).
- Si algo falta, el formulario lo dice **antes de guardar**, en un recuadro rojo con lo que hay que completar.

### Ver el historial y corregir un error

![Movimientos recientes](manual/img/10_movimientos_recientes.png)

En **Movimientos** ves los últimos registros con quién, cuándo y por qué. **Historial** permite filtrar por fechas, tipo, producto, lote o categoría.

![Historial de movimientos](manual/img/11_historial.png)

Para deshacer un movimiento equivocado usa **Corregir**: el sistema registra el movimiento contrario y lo enlaza con el original (por ejemplo, corregir una salida de 4 unidades suma 4 unidades de vuelta). Un movimiento solo se puede corregir una vez; si hay que ajustar de nuevo, se registra un movimiento nuevo.

## 8. Consultar el inventario

![Inventario general](manual/img/19_inventario_general.png)

**Inventario** muestra tres listas: **General** (tienda + peluquería), **Tienda** y **Peluquería**. En cada una verás código, producto (haz clic para abrir su ficha), categoría, contenido, **lotes** (cuántos y cuál vence primero) y el estado:

| Estado | Significa |
|---|---|
| **Disponible** (verde) | Hay stock suficiente. |
| **Stock bajo** (amarillo) | Quedan menos unidades que el mínimo definido (pero todavía hay). |
| **Agotado** (rojo) | No quedan unidades. |

Cada lista calcula su estado con su propio mínimo: un producto puede estar *Disponible* en tienda y con *Stock bajo* en peluquería. Una lista muestra los productos que hoy tienen unidades **o que alguna vez estuvieron allí**, para que veas también los agotados.

Se puede buscar por nombre, código, categoría o número de lote, y filtrar por categoría y subcategoría.

## 9. Alertas de vencimiento

![Alertas de vencimiento](manual/img/12_alertas.png)

Esta pantalla reúne los lotes con unidades que ya vencieron, vencen hoy, no tienen fecha o están por vencer. El sistema emite **tres avisos** a medida que se acerca la fecha: uno temprano, uno intermedio y uno urgente. Por defecto se activan a **150, 90 y 30 días** antes de vencer.

Cada lote tiene accesos directos para **trasladarlo o registrar su merma**. Importante: **el sistema no descuenta stock por sí solo**; tú decides qué hacer con cada lote.

### Cambiar los plazos de aviso (administradoras)

![Parámetros del sistema](manual/img/14_parametros.png)

En **Gestión de usuarios → Parámetros del sistema** se definen los días de cada aviso. Deben ir de menor a mayor (urgente < intermedio < temprano). Los cambios se aplican de inmediato y quedan en la bitácora.

## 10. Reportes

![Reportes](manual/img/13_reportes.png)

En **Reportes** descargas la información para revisarla o archivarla:

- **Catálogo de productos:** ficha completa, existencias y estado (Excel o CSV).
- **Inventario:** totales, tienda y peluquería, con filtros por categoría y subcategoría (Excel o CSV).
- **Lotes:** vencimiento, estado y ubicación (Excel o CSV).
- **Historial de movimientos:** con rango de fechas opcional (CSV).
- **Bitácora de auditoría:** solo administradoras (CSV).

*Excel* abre con formato listo (encabezados, filtros). *CSV* es el formato simple para otros programas. Si Excel muestra mal las tildes en un CSV, ábrelo desde *Datos → Desde texto/CSV* y elige codificación UTF-8.

## 11. Administración: personas, roles y bitácora

Solo las **administradoras** ven **Gestión de usuarios**.

![Gestión de usuarios](manual/img/15_gestion_usuarios.png)

### Crear una persona

![Crear usuario](manual/img/16_crear_usuario.png)

1. **Gestión de usuarios → + Crear usuario.**
2. Completa nombre, apellidos, correo, nombre de usuario y elige el **rol**.
3. **Define tú la contraseña inicial** (mínimo 8 caracteres, que no sea muy común ni solo números). Entrégasela a la persona por un medio seguro; podrás restablecerla cuando haga falta.
4. La cuenta queda activa y con el correo confirmado, por lo que la persona puede entrar de inmediato.

### Qué puede hacer cada rol

| Rol | Puede |
|---|---|
| **Administrador** | Todo, incluida la gestión de personas, parámetros y bitácora. |
| **Gestor Operativo** | Todo el inventario: crear, editar y eliminar productos, lotes y movimientos. No gestiona personas. |
| **Operador** | Ver, crear y editar productos, lotes y movimientos. No elimina. |
| **Auditor** | Solo consultar productos, lotes y movimientos. |
| **Consulta** | Solo consultar productos y lotes. |

Pasa el cursor (o toca el signo **?**) junto al nombre de cada rol en la pantalla para ver su descripción. También puedes crear **roles personalizados** y **grupos de trabajo** (por ejemplo, "Tienda" o "Peluquería") con permisos extra.

### Otras acciones sobre una cuenta

- **Editar** nombre, correo o rol.
- **Desactivar / activar** una cuenta (la persona deja de poder entrar, sin perder su historial).
- **Restablecer contraseña:** el sistema pide *tu* contraseña actual para confirmar que eres tú.
- Las cuentas con rol **Administrador** aparecen marcadas con 🔒 **Cuenta protegida**: no se editan desde este panel, para evitar quedarse sin acceso al sistema. El rol Administrador también es fijo.

### Bitácora (historial de actividad)

![Bitácora](manual/img/17_bitacora.png)

Registra quién hizo qué y cuándo en la administración: altas y cambios de personas, permisos, parámetros y eliminaciones de productos, con el valor anterior y el nuevo. **No se puede borrar ni editar.** Se puede filtrar y descargar desde **Reportes**.

## 12. Usar el sistema en el celular

El sistema se adapta a pantallas pequeñas. El menú se abre con el botón verde de arriba a la izquierda, y las tablas se muestran como **tarjetas**: cada producto o lote es una tarjeta con sus datos.

| Listado en el celular | Menú |
|---|---|
| ![Productos en el celular](manual/img/20_movil_productos.png) | ![Menú en el celular](manual/img/21_movil_menu.png) |

## 13. Si algo no sale: mensajes frecuentes

| Mensaje | Qué significa y qué hacer |
|---|---|
| *Elige el lote del producto…* | Falta elegir el lote. Si el producto no tiene lotes, primero registra la mercadería. |
| *Este lote no se puede vender: está vencido, vence hoy o no tiene fecha…* | Usa otro lote, o registra *Uso en salón*, un traslado o la merma. |
| *Stock insuficiente en Tienda (disponibles: N)* | Hay menos unidades que las que intentas sacar. Revisa la ubicación o la cantidad. |
| *Ya existe este producto (SKU…)* | El producto ya está en el catálogo. Búscalo en **Productos**. |
| *Ya existe un lote con este código y vencimiento* | Es el mismo lote de antes: sumar la cantidad es lo habitual. |
| *Este movimiento ya fue corregido* | Cada movimiento se corrige una sola vez; registra uno nuevo si hace falta. |
| *Indica la unidad del contenido…* | Escribiste un contenido sin unidad (g, kg, ml, l). |
| *Este producto tiene historial y no se puede eliminar* | Desactívalo con la casilla de **Activo**. |
| La cuenta no entra / se bloqueó | Tras 5 intentos fallidos se bloquea 15 minutos. Una administradora puede restablecer la contraseña. |
| La sesión se cerró sola | Pasó el tiempo de inactividad (15 minutos para Administrador, 60 para los demás roles). Vuelve a ingresar. |

Si ves un error que no está aquí, anota qué estabas haciendo, la hora y una captura de pantalla.

## 14. Glosario

- **SKU / código:** identificador único del producto, generado por el sistema (por ejemplo ETN-013).
- **Lote:** tanda de mercadería con la misma etiqueta del fabricante y la misma fecha de vencimiento.
- **Código del fabricante:** número de lote impreso en el envase.
- **Movimiento:** cualquier cambio de stock (entrada, salida o traslado). No se borra.
- **Traslado:** pasar unidades de Tienda a Peluquería o al revés.
- **Merma:** pérdida de producto (rotura, derrame, daño). Requiere explicación.
- **Stock mínimo:** número de unidades bajo el cual el producto se marca como *Stock bajo*.
- **Bitácora:** registro inalterable de las acciones de administración.
