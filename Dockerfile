# Imagen para ejecutar "Riza tus Rizos" en cualquier computador o servidor con Docker.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Junta los archivos estáticos (CSS, imágenes). La clave de aquí solo sirve para construir la imagen.
RUN SECRET_KEY=solo-para-construir DEBUG=false python manage.py collectstatic --noinput \
    && sed -i 's/\r$//' docker-entrypoint.sh \
    && chmod +x docker-entrypoint.sh \
    && useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000
CMD ["./docker-entrypoint.sh"]
