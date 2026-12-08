"""Ordena el catálogo ya cargado: mayúsculas, contenido en la unidad natural y aviso de posibles duplicados.

Sin opciones solo muestra qué cambiaría. Con --aplicar guarda los cambios.
Con --quitar-contenido-del-nombre también saca '1KL', '90 G'… de los nombres (ese dato va en la columna Contenido).
"""
from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction

from inventario.contenido import (
    clave_contenido, clave_nombre_producto, normalizar_contenido, obtener_unidad, quitar_contenido_del_nombre,
)
from inventario.models import Categoria, Marca, Producto


class Command(BaseCommand):
    help = "Normaliza nombres (mayúsculas), contenido (1000 g → 1 kg) y detecta duplicados."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Guarda los cambios (por defecto solo muestra).")
        parser.add_argument("--quitar-contenido-del-nombre", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opciones):
        cambios = 0
        for modelo in (Marca, Categoria):
            for obj in modelo.objects.all():
                nuevo = " ".join(obj.nombre.split()).upper()
                if nuevo != obj.nombre:
                    cambios += 1
                    self.stdout.write(f"{modelo.__name__}: {obj.nombre} → {nuevo}")
                    obj.nombre = nuevo
                    obj.save(update_fields=["nombre"])
        grupos = defaultdict(list)
        for p in Producto.objects.select_related("unidad_medida", "marca").order_by("codigo"):
            nombre = " ".join(p.nombre.split())
            if opciones["quitar_contenido_del_nombre"]:
                nombre = quitar_contenido_del_nombre(nombre) or nombre
            nombre = nombre.upper()
            formato = " ".join(p.formato.split()).upper()
            valor, unidad = p.contenido_neto, p.unidad_medida
            if valor is not None and unidad is not None:
                nuevo_valor, simbolo = normalizar_contenido(valor, unidad.simbolo)
                if (nuevo_valor, simbolo) != (valor, unidad.simbolo):
                    valor, unidad = nuevo_valor, obtener_unidad(simbolo)
            if (nombre, formato, valor, unidad) != (p.nombre, p.formato, p.contenido_neto, p.unidad_medida):
                cambios += 1
                self.stdout.write(f"{p.codigo}: {p.nombre} → {nombre}")
                p.nombre, p.formato, p.contenido_neto, p.unidad_medida = nombre, formato, valor, unidad
                p.save(update_fields=["nombre", "formato", "contenido_neto", "unidad_medida", "fecha_actualizacion"])
            grupos[(clave_nombre_producto(nombre), p.marca_id,
                    clave_contenido(valor, unidad.simbolo if unidad else ""))].append(p)
        repetidos = [g for g in grupos.values() if len(g) > 1]
        for g in repetidos:
            self.stdout.write(self.style.WARNING(
                "Posible duplicado: " + " | ".join(f"{p.codigo} {p.nombre}" for p in g)
                + "  (revísalo y desactiva el que sobre; no se fusionan solos)"
            ))
        self.stdout.write(f"{cambios} cambio(s). {len(repetidos)} grupo(s) de posibles duplicados.")
        if not opciones["aplicar"]:
            transaction.set_rollback(True)
            self.stdout.write("Solo simulación: agrega --aplicar para guardar.")
