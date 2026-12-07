# Guía: subir los cambios a GitHub (para quien no programa)

Se usa **GitHub Desktop**, un programa con botones. Descárgalo e instálalo desde https://desktop.github.com e inicia sesión con tu cuenta de GitHub.

## Una sola vez
1. En GitHub Desktop: **File → Clone repository** y elige `Proyecto-Integrado` (si ya lo tienes clonado, ábrelo desde **File → Add local repository**).
2. Anota en qué carpeta quedó (la ves en **Repository → Show in Explorer**).

## Cada vez que recibas un ZIP nuevo
1. **Crea una rama de trabajo** (así no tocas la principal hasta estar segura): arriba, **Current Branch → New Branch**, nombre `avance-2026-12-07` (cambia la fecha cada día), **Create Branch**.
2. **Descomprime el ZIP** y copia **todo su contenido** dentro de la carpeta del repositorio. Cuando pregunte, elige **Reemplazar los archivos**. No borres las carpetas `.git` ni el archivo `.env`.
3. Vuelve a GitHub Desktop: a la izquierda aparece la lista de archivos cambiados.
4. Abajo a la izquierda, en **Summary**, escribe una frase corta (por ejemplo: "Modelo base de saldos y movimientos") y pulsa **Commit to avance-2026-12-07**.
5. Pulsa **Publish branch** (arriba a la derecha). Si ya estaba publicada, el botón dice **Push origin**.
6. Pulsa **Create Pull Request**. Se abre GitHub en el navegador: pulsa **Create pull request** y espera a que termine de cargar.
7. Cuando revisemos las pruebas juntas, pulsa **Merge pull request → Confirm merge**.

## Antes de la primera vez con este ZIP
Tu archivo `.env` local debe tener estas dos líneas nuevas (sin ellas el sistema no arranca):

```
SECRET_KEY=pega-aqui-una-clave-larga-y-secreta
DEBUG=true
```

Para generar la clave, en la terminal del proyecto: `python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"`.

En el servidor (Render) también debe existir la variable de entorno `SECRET_KEY`. **Si no existe, el sistema se detendrá al desplegar.** Defínela antes de unir los cambios a la rama principal.

## Base de datos
Los cambios incluyen migraciones que transforman la base de datos. **Aplícalas primero en la rama de pruebas de Neon**, nunca directamente en la principal:
1. En Neon, crea una rama nueva a partir de la principal (copia de los datos).
2. Pon su dirección en `DATABASE_URL` de tu `.env`.
3. En la terminal del proyecto: `python manage.py migrate`.
4. Entra al sistema y revisa que los lotes y las existencias sean los esperados.

Las migraciones no se pueden deshacer: si algo sale mal, se vuelve a crear la rama de Neon desde la principal.
