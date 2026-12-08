# Guía de despliegue · Poner el sistema en internet

Esta guía lleva el sistema desde el código hasta una dirección web que Sandra y su equipo puedan usar. Está escrita para hacerse **con cuentas a nombre de Sandra** (la dueña del negocio), de modo que ella sea la propietaria de los datos y del servicio.

> **Nota:** las páginas de Render, Neon y GitHub cambian sus menús con frecuencia. Si un botón se llama distinto, busca el equivalente; los conceptos son los mismos. Los límites y precios de los planes gratuitos también cambian: revísalos en sus páginas de precios antes de decidir.

## Qué se necesita

| Servicio | Para qué | Costo |
|---|---|---|
| **GitHub** | Guardar el código y publicarlo | Gratis |
| **Neon** | La base de datos (PostgreSQL) en la nube | Plan gratuito disponible |
| **Render** | Ejecutar el sistema y darle una dirección web | Plan gratuito disponible (se duerme sin uso); plan de pago para que no se duerma |
| Brevo (opcional) | Enviar correos | Plan gratuito; ver [Configuración de correo](CONFIGURACION_CORREO.md) |

Lo que **no** se necesita para empezar: dominio propio, correo corporativo ni tarjetas para los planes gratuitos (revisa si el proveedor las pide).

## Paso 1 · Cuentas

Crea (o ten a mano) las cuentas de GitHub, Neon y Render con el correo de Sandra. Conviene activar la verificación en dos pasos en las tres y guardar las contraseñas en un administrador de contraseñas.

## Paso 2 · Base de datos en Neon

1. En Neon, crea un **proyecto** (por ejemplo `riza-tus-rizos`). Elige una región cercana (para Chile, la de São Paulo suele ser la más cercana).
2. Copia la **cadena de conexión** (empieza con `postgresql://…` y termina con `?sslmode=require`). Es el valor de `DATABASE_URL`. **Trátala como una contraseña**: no la pegues en chats, correos ni en el repositorio.
3. Recomendado: crea una **rama** llamada `pruebas` (copia de la principal) para probar cambios sin tocar los datos reales, y marca la rama principal como protegida si tu plan lo permite.

## Paso 3 · Código en GitHub

1. Crea un repositorio **privado** en la cuenta de Sandra (o transfiere el existente a ella).
2. Sube el código siguiendo la [guía de GitHub Desktop](GUIA_SUBIR_CAMBIOS_A_GITHUB.md). Verifica que **no se suba el archivo `.env`** (ya está excluido en `.gitignore`).

## Paso 4 · Publicar en Render

El archivo `render.yaml` del proyecto ya describe el servicio.

1. En Render: **New → Blueprint**, conecta el repositorio y elige el que acabas de crear.
2. Render lee `render.yaml` y propone el servicio `riza-tus-rizos`. Te pedirá el valor de **`DATABASE_URL`**: pega la cadena de Neon del paso 2. (`SECRET_KEY` la crea Render sola; `DEBUG` queda en `false`.)
3. Pulsa **Apply** y espera. El primer despliegue ejecuta `build.sh`, que instala dependencias, junta los archivos estáticos y **aplica las migraciones** (crea las tablas). Tarda unos minutos.
4. Cuando termine verás una dirección del tipo `https://riza-tus-rizos.onrender.com`. Ábrela: debe aparecer la pantalla de ingreso.

Si prefieres crear el servicio a mano (**New → Web Service**): *Build command* `./build.sh`, *Start command* `gunicorn config.wsgi:application`, *Health check path* `/login/`, y las variables `DEBUG=false`, `SECRET_KEY` (una cadena larga y aleatoria), `DATABASE_URL`, `PYTHON_VERSION=3.13.0` y `SESSION_IDLE_MINUTES=60`.

## Paso 5 · Crear la primera administradora

El plan gratuito de Render **no ofrece consola**, así que la cuenta se crea desde tu computador, conectándote a la base de producción **por un momento**:

1. En tu computador, en la carpeta del proyecto con el entorno activado (`.venv`), define temporalmente la cadena de Neon de **producción**. En PowerShell:
   ```powershell
   $env:DATABASE_URL = "postgresql://…cadena de producción…"
   $env:SECRET_KEY = "cualquier-texto-temporal"
   ```
2. Crea la cuenta:
   ```powershell
   python manage.py crear_administrador --correo sandra@sucorreo.cl --nombre Sandra --apellidos Apellido
   ```
   El comando pide la contraseña dos veces (no se muestra ni se guarda en ningún archivo). Debe tener al menos 8 caracteres y no ser una clave común.
3. Cierra esa ventana de PowerShell para que la variable desaparezca. **No uses `createsuperuser`**: en producción esa cuenta no podría iniciar sesión porque le falta el registro de cuenta verificada.
4. Entra a la dirección web con ese correo y contraseña. Desde **Gestión de usuarios** crea las demás cuentas.

## Paso 6 · Carga inicial de datos

Con la sesión iniciada, importa la planilla desde **Productos → Importar desde Excel** (revisar primero, luego importar). Si la base ya trae datos de pruebas que no deben quedar, hazlo sobre una base de producción **vacía**. Para ordenar datos ya cargados existe `python manage.py normalizar_catalogo` (ver el [manual técnico](MANUAL_TECNICO.md#9-comandos-de-gestión)).

## Lista de verificación al terminar

- [ ] La dirección abre con candado (https) y muestra el ingreso.
- [ ] Sandra puede iniciar sesión y cerrar sesión.
- [ ] Se creó una cuenta de prueba con rol *Consulta* y solo ve lo permitido.
- [ ] Se registró una mercadería y un movimiento de prueba (y se corrigió).
- [ ] **Se hizo un primer respaldo** (ver [Respaldos y restauración](RESPALDOS_Y_RESTAURACION.md)).
- [ ] `DEBUG` está en `false` y el repositorio no contiene claves ni el archivo `.env`.

## Actualizar el sistema

1. Cambia el código (o recibe una versión nueva) y súbelo a GitHub con GitHub Desktop.
2. Render detecta el cambio y vuelve a desplegar solo; `build.sh` aplica las migraciones nuevas. Si desactivaste el despliegue automático, usa **Manual Deploy** en Render.
3. Antes de una actualización grande, haz un respaldo o crea una rama de Neon como punto de retorno.
4. Si algo sale mal, en Render puedes volver al despliegue anterior (**Rollback**) y, si hubo migraciones, restaurar el respaldo.

## Plan gratuito: lo que hay que saber

- **Render gratuito** apaga el servicio tras un tiempo sin visitas; la primera carga después tarda hasta un minuto. Para que esté siempre listo, pasa a un plan de pago.
- **Neon gratuito** tiene límites de almacenamiento y de tiempo de historial para recuperar datos. Por eso conviene respaldar por tu cuenta.
- Ambos pueden cambiar sus condiciones; revisa periódicamente.

## Alternativa: Docker en un servidor propio

Si Sandra prefiere un servidor propio (por ejemplo, un VPS) en lugar de Render, el proyecto trae `Dockerfile` y `docker-compose.yml`. Resumen: instalar Docker, copiar el proyecto, crear un `.env` con `SECRET_KEY`, `DEBUG=false`, `ALLOWED_HOSTS` (tu dominio), `CSRF_TRUSTED_ORIGINS` (`https://tu-dominio`) y `DATABASE_URL`, y poner delante un proxy con HTTPS (Caddy o Nginx). El `docker-compose.yml` incluido está pensado para **uso local o de pruebas** (usa `DEBUG=true` y una base local); para producción hay que ajustarlo. Ver el [README](../README.md).

## Qué hacer si algo falla

| Síntoma | Causa probable y solución |
|---|---|
| Render muestra *Build failed* | Revisa el registro: casi siempre es un error de dependencias o de migración. Corrígelo y vuelve a desplegar. |
| Página con error 400 | Falta el dominio en `ALLOWED_HOSTS` (solo en servidores propios). |
| Al enviar un formulario sale un error de seguridad (CSRF) | Falta el dominio en `CSRF_TRUSTED_ORIGINS` (dominio propio). |
| *Se redirigió demasiadas veces* | El proxy no está avisando que usa HTTPS; en Render funciona sin cambios. |
| No puedo entrar con la cuenta creada | La cuenta debe crearse con `crear_administrador` o desde el panel; `createsuperuser` no sirve en producción. |
| La primera carga es lenta | El plan gratuito se había dormido. |
