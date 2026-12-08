# Configuración de correo (Brevo) · Futura

**Estado actual:** el sistema **funciona sin enviar correos**. La administradora crea las cuentas y define la contraseña inicial, y la cuenta queda con el correo ya verificado. Esta guía deja documentado cómo activar el envío real cuando Sandra tenga un dominio propio y quiera usarlo.

## Dónde se usa el correo hoy

- El enlace de verificación por correo existe, pero solo se usa desde el panel de Django (`/admin`) al crear o cambiar el correo de una cuenta. El enlace expira a los 15 minutos.
- En la aplicación normal (**Gestión de usuarios**) no se envía nada.
- Sin configuración SMTP, Django escribe el mensaje en la consola del servidor en lugar de enviarlo. No se pierde ni se entrega a nadie.

## Qué se necesita

1. Una cuenta en [Brevo](https://www.brevo.com) (existe plan gratuito con límite diario de envíos; revisa el vigente).
2. Un **remitente verificado**. Lo recomendable es un **dominio propio** autenticado (registros SPF/DKIM/DMARC en el DNS); enviar desde direcciones de Gmail o similares suele terminar en spam o rechazado.
3. La **clave SMTP** (pestaña *SMTP & API* de Brevo). **No** es la clave API.

## Variables de entorno

| Variable | Valor |
|---|---|
| `EMAIL_BACKEND` | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_HOST` | `smtp-relay.brevo.com` |
| `EMAIL_PORT` | `587` |
| `EMAIL_USE_TLS` | `true` (y `EMAIL_USE_SSL` en `false`; no pueden estar ambas activas) |
| `EMAIL_HOST_USER` | Usuario SMTP que muestra Brevo |
| `EMAIL_HOST_PASSWORD` | Clave SMTP (secreta) |
| `DEFAULT_FROM_EMAIL` | Remitente verificado, p. ej. `Riza tus Rizos <no-responder@tudominio.cl>` |

En **Render**: *Environment* → agregar cada variable → guardar (se vuelve a desplegar). En un computador: en el archivo `.env` (nunca se sube a Git).

## Probar

1. Con las variables definidas, abre una consola con el entorno activado y ejecuta:
   ```
   python manage.py shell -c "from django.core.mail import send_mail; print(send_mail('Prueba', 'Funciona', None, ['tu@correo.cl']))"
   ```
   Debe imprimir `1` y llegar el correo (revisa spam).
2. Crea una cuenta de prueba desde `/admin` y comprueba que llega el enlace.

## Si algo falla

| Síntoma | Causa probable |
|---|---|
| Error de autenticación | Se usó la clave API en vez de la clave SMTP, o el usuario no coincide. |
| El correo no llega | Remitente o dominio sin verificar; revisa spam y el registro de envíos de Brevo. |
| Tiempo de espera agotado | Puerto bloqueado; prueba 587 con TLS (el tiempo máximo es `EMAIL_TIMEOUT`, 10 s). |

## Trabajo futuro sugerido

Enviar un correo con la contraseña temporal al crear una cuenta, y un flujo de "olvidé mi contraseña". Hoy la recuperación de acceso la hace una administradora desde **Gestión de usuarios**.
