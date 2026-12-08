import io

import openpyxl
from django.test import TestCase
from django.urls import reverse

from .importacion import importar_planilla
from .models import Lote, Marca, Movimiento, Producto, SaldoLote
from .testutils import crear_usuario


def _xlsx(productos, lotes=()):
    libro = openpyxl.Workbook()
    hp = libro.active
    hp.title = "Productos"
    hp.append(["sku", "nombre", "marca", "categoria", "formato", "contenido_neto", "unidad_contenido", "precio_venta", "stock_minimo"])
    for f in productos:
        hp.append(f)
    hl = libro.create_sheet("Lotes")
    hl.append(["sku", "ubicacion", "codigo_fabricante", "fecha_vencimiento", "cantidad", "costo_unitario"])
    for f in lotes:
        hl.append(f)
    b = io.BytesIO()
    libro.save(b)
    b.seek(0)
    return b


PRODUCTOS = [
    [None, "Shampoo Nourishing 250 ML", "Etniker", "Shampoo", "Botella", 250, "ml", 15500, 3],
    [None, "Crema para peinar", "Etniker", "Crema de peinar", "Pote", 300, "g", 20990, None],
]


class ImportacionTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario()

    def test_revisar_no_guarda_nada(self):
        r = importar_planilla(_xlsx(PRODUCTOS), self.usuario, solo_revisar=True)
        self.assertTrue(r.ok)
        self.assertEqual(r.productos_creados, 2)
        self.assertEqual(Producto.objects.count(), 0)
        self.assertEqual(Marca.objects.count(), 0)

    def test_importa_y_es_idempotente(self):
        r = importar_planilla(_xlsx(PRODUCTOS), self.usuario, solo_revisar=False)
        self.assertEqual(Producto.objects.count(), 2)
        self.assertTrue(Producto.objects.filter(codigo="ETN-001").exists())
        r = importar_planilla(_xlsx([[None, "SHAMPOO nourishing 250 ml.", "etniker", "Shampoo", None, None, None, 1, 1]]),
                              self.usuario, solo_revisar=False)
        self.assertEqual(r.productos_existentes, 1)
        self.assertEqual(Producto.objects.count(), 2)

    def test_lotes_crean_stock_una_sola_vez(self):
        importar_planilla(_xlsx(PRODUCTOS), self.usuario, solo_revisar=False)
        lotes = [["ETN-001", "Tienda", "LT1", None, 12, 9500]]
        archivo = _xlsx(PRODUCTOS, lotes)
        r = importar_planilla(archivo, self.usuario, solo_revisar=False)
        self.assertEqual(r.lotes_creados, 1)
        archivo.seek(0)
        r = importar_planilla(archivo, self.usuario, solo_revisar=False)
        self.assertEqual(r.lotes_repetidos, 1)
        self.assertEqual(Lote.objects.count(), 1)
        self.assertEqual(Producto.objects.get(codigo="ETN-001").stock, 12)
        self.assertEqual(Movimiento.objects.get().motivo, Movimiento.Motivo.APERTURA)

    def test_error_cancela_todo(self):
        malo = PRODUCTOS + [[None, "Otro", "Etniker", "Shampoo", None, None, None, -5, None]]
        r = importar_planilla(_xlsx(malo), self.usuario, solo_revisar=False)
        self.assertFalse(r.ok)
        self.assertEqual(Producto.objects.count(), 0)

    def test_lote_de_producto_inexistente_da_error(self):
        r = importar_planilla(_xlsx([], [["XXX-999", "Tienda", "", None, 3, None]]), self.usuario, solo_revisar=False)
        self.assertFalse(r.ok)

    def test_vista_exige_permiso_y_archivo_xlsx(self):
        sin = crear_usuario("lector", superusuario=False)
        self.client.force_login(sin)
        self.assertEqual(self.client.get(reverse("importar_planilla")).status_code, 403)
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.get(reverse("importar_planilla")).status_code, 200)
        r = self.client.post(reverse("importar_planilla"), {"archivo": io.BytesIO(b"x"), "accion": "revisar"})
        self.assertEqual(r.status_code, 200)
