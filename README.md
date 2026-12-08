# Riza tus Rizos · Sistema de inventario

Aplicación web (Django + PostgreSQL) para controlar el inventario de **Riza tus Rizos**: catálogo de productos, lotes con vencimiento, movimientos entre Tienda y Peluquería, alertas, reportes y control de acceso por roles.

## Documentación

| Documento | Para quién |
|---|---|
| [Manual de usuario](docs/MANUAL_DE_USUARIO.md) | Sandra y su equipo: uso diario |
| [Manual técnico](docs/MANUAL_TECNICO.md) | Quien mantenga o extienda el sistema |
| [Guía de despliegue](docs/GUIA_DESPLIEGUE.md) | Publicar en Render + Neon |
| [Respaldos y restauración](docs/RESPALDOS_Y_RESTAURACION.md) | Cuidar los datos |
| [Configuración de correo](docs/CONFIGURACION_CORREO.md) | Brevo (opcional, futuro) |
| [Decisiones y alcance](docs/DECISIONES_Y_ALCANCE.md) | Qué incluye y qué no esta entrega |
| [Bitácora de avances](docs/BITACORA_DE_AVANCES.md) y [evidencias](docs/evidencias/) | Trazabilidad y pruebas |
| [Subir cambios a GitHub](docs/GUIA_SUBIR_CAMBIOS_A_GITHUB.md) | Uso de GitHub Desktop |

## Puesta en marcha en tu computador

Requisitos: Python 3.13 (3.10+ debería funcionar) y una base PostgreSQL (puede ser un proyecto gratuito de [Neon](https://neon.tech) o una local).

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edita `.env`: pon tu `DATABASE_URL` y, para desarrollo, `DEBUG=true`. **Nunca subas `.env` a Git** (ya está excluido). Usa una base de pruebas, no la de producción.

```powershell
python manage.py migrate
python manage.py crear_administrador --correo tu@correo.cl --nombre Tu --apellidos Apellido
python manage.py runserver
```

Abre http://127.0.0.1:8000/ e ingresa con ese correo. (No uses `createsuperuser`: en producción esa cuenta no puede iniciar sesión.)

## Pruebas

```powershell
python manage.py test
```

Usa una base temporal propia; no modifica tus datos.

## Con Docker (local o pruebas)

```powershell
docker compose up --build
```

Levanta el sistema en http://localhost:8000 con una base PostgreSQL local. Después ejecuta `docker compose exec web python manage.py crear_administrador --correo … --nombre … --apellidos …`. *La imagen no se construyó en el entorno de desarrollo de esta entrega; si falla, ver el Dockerfile y avisar.* Para producción, usa la [guía de despliegue](docs/GUIA_DESPLIEGUE.md).

## Estructura

`config/` ajustes · `inventario/` catálogo, lotes, movimientos, reportes · `cuentas/` personas, roles y bitácora · `docs/` documentación y evidencias. Detalle en el [manual técnico](docs/MANUAL_TECNICO.md).
