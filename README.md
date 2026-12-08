# Riza tus Rizos · Sistema de inventario

Aplicación web (Django + PostgreSQL) para controlar el inventario de **Riza tus Rizos**: catálogo de productos, lotes con vencimiento, movimientos entre Tienda y Peluquería, alertas, reportes y control de acceso por roles.

## Documentación

La documentación (manuales, despliegue, respaldos, decisiones y bitácora) se entrega en una carpeta anexa, aparte del código.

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

Levanta el sistema en http://localhost:8000 con una base PostgreSQL local. Después ejecuta `docker compose exec web python manage.py crear_administrador --correo … --nombre … --apellidos …`. *La imagen no se construyó en el entorno de desarrollo de esta entrega; si falla, ver el Dockerfile y avisar.* Para producción, ver la guía de despliegue de la documentación anexa.

## Estructura

`config/` ajustes · `inventario/` catálogo, lotes, movimientos, reportes · `cuentas/` personas, roles y bitácora. Detalle en el manual técnico de la documentación anexa.
