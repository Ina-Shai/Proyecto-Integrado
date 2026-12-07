from django.test import TestCase
from django.urls import reverse

from .testutils import crear_lote_con_stock, crear_producto, crear_usuario
from .views import _neutralizar_formula


class NeutralizarFormulaTests(TestCase):
    """RNF02: las celdas que empiezan con =, +, - o @ no deben ejecutarse como fórmula en Excel."""

    def test_antepone_apostrofo_a_prefijos_peligrosos(self):
        for texto in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\tdato"):
            self.assertEqual(_neutralizar_formula(texto), "'" + texto)

    def test_no_modifica_texto_normal_ni_el_guion_de_relleno(self):
        for texto in ("Shampoo", "-", "", "12"):
            self.assertEqual(_neutralizar_formula(texto), texto)

    def test_no_modifica_numeros(self):
        self.assertEqual(_neutralizar_formula(5), 5)


class ExportacionNeutralizaFormulasTests(TestCase):
    def test_exportacion_no_deja_formulas_activas(self):
        usuario = crear_usuario("admin-x")
        producto = crear_producto('=HYPERLINK("http://malo")')
        crear_lote_con_stock(producto, 3, usuario)
        self.client.force_login(usuario)
        respuesta = self.client.get(reverse("exportar_historial_movimientos"))
        contenido = b"".join(respuesta.streaming_content).decode("utf-8")
        self.assertIn("'=HYPERLINK", contenido)
        self.assertNotIn(";=HYPERLINK", contenido)
