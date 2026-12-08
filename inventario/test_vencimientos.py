from datetime import date, timedelta

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .servicios_vencimientos import clasificar_vencimiento
from .testutils import crear_lote_con_stock, crear_producto, crear_usuario


class VencimientoTests(SimpleTestCase):

    def setUp(self):
        self.hoy = date(2026, 11, 25)

    def test_lote_vencido(self):
        resultado = clasificar_vencimiento(
            self.hoy - timedelta(days=1),
            self.hoy,
        )
        self.assertEqual(resultado["estado"], "Vencido")

    def test_vence_hoy(self):
        resultado = clasificar_vencimiento(
            self.hoy,
            self.hoy,
        )
        self.assertEqual(resultado["estado"], "Vence hoy")

    def test_por_vencer_dentro_de_30_dias(self):
        for dias in (1, 30):
            resultado = clasificar_vencimiento(self.hoy + timedelta(days=dias), self.hoy)
            self.assertEqual(resultado["estado"], "Por vencer · dentro de 30 días")

    def test_por_vencer_dentro_de_3_meses(self):
        resultado = clasificar_vencimiento(
            self.hoy + timedelta(days=31),
            self.hoy,
        )
        self.assertEqual(
            resultado["estado"],
            "Por vencer · dentro de 3 meses",
        )

    def test_limite_5_meses_y_vigente(self):
        self.assertEqual(
            clasificar_vencimiento(self.hoy + timedelta(days=150), self.hoy)["estado"],
            "Por vencer · entre 3 y 5 meses",
        )
        self.assertEqual(
            clasificar_vencimiento(self.hoy + timedelta(days=151), self.hoy)["estado"],
            "Vigente · después de 5 meses",
        )

    def test_limite_3_meses(self):
        resultado = clasificar_vencimiento(
            self.hoy + timedelta(days=90),
            self.hoy,
        )
        self.assertEqual(
            resultado["estado"],
            "Por vencer · dentro de 3 meses",
        )

    def test_por_vencer_entre_3_y_5_meses(self):
        resultado = clasificar_vencimiento(
            self.hoy + timedelta(days=120),
            self.hoy,
        )
        self.assertEqual(
            resultado["estado"],
            "Por vencer · entre 3 y 5 meses",
        )

    def test_vigente_despues_de_5_meses(self):
        resultado = clasificar_vencimiento(
            self.hoy + timedelta(days=180),
            self.hoy,
        )
        self.assertEqual(
            resultado["estado"],
            "Vigente · después de 5 meses",
        )

    def test_sin_fecha(self):
        resultado = clasificar_vencimiento(
            None,
            self.hoy,
        )
        self.assertEqual(
            resultado["estado"],
            "Sin fecha de vencimiento",
        )


class AlertasViewTests(TestCase):
    """RF13: avisos a 150, 90 y 30 días; un lote sin fecha es visible; solo importan lotes con stock."""

    def setUp(self):
        self.usuario = crear_usuario("alertas")
        self.client.force_login(self.usuario)
        producto = crear_producto("Producto de alertas")
        self.lotes = {
            "vencido": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=-1),
            "hoy": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=0),
            "un_mes": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=20),
            "tres_meses": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=80),
            "cinco_meses": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=140),
            "vigente": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=400),
            "sin_fecha": crear_lote_con_stock(producto, 1, self.usuario, vence_en_dias=None),
        }

    def ids(self, respuesta):
        return {lote.identificador for lote in respuesta.context["lotes"]}

    def test_lista_por_defecto_muestra_alertas_y_lotes_sin_fecha_pero_no_los_vigentes(self):
        ids = self.ids(self.client.get(reverse("alertas")))
        for clave in ("vencido", "hoy", "un_mes", "tres_meses", "cinco_meses", "sin_fecha"):
            self.assertIn(self.lotes[clave].identificador, ids, clave)
        self.assertNotIn(self.lotes["vigente"].identificador, ids)

    def test_filtro_todos_incluye_los_vigentes(self):
        ids = self.ids(self.client.get(reverse("alertas"), {"estado": "todos"}))
        self.assertIn(self.lotes["vigente"].identificador, ids)

    def test_los_lotes_sin_unidades_no_generan_alerta(self):
        from .models import ubicacion_tienda
        from .servicios import registrar_movimiento
        lote = self.lotes["vencido"]
        registrar_movimiento(
            tipo="salida", producto=lote.producto, lote=lote, cantidad=1, responsable=self.usuario,
            motivo="merma", origen=ubicacion_tienda(), observaciones="Vencido",
        )
        self.assertNotIn(lote.identificador, self.ids(self.client.get(reverse("alertas"))))

    def test_el_resumen_cuenta_por_nivel(self):
        resumen = self.client.get(reverse("alertas")).context["resumen"]
        self.assertEqual(resumen, {"vencidos": 1, "vence_hoy": 1, "proximos": 3, "sin_fecha": 1})

    def test_los_botones_de_accion_llevan_al_formulario_prellenado(self):
        lote = self.lotes["un_mes"]
        respuesta = self.client.get(reverse("movimiento_nuevo"), {"lote": lote.pk, "tipo": "traslado"})
        self.assertEqual(respuesta.status_code, 200)
        formulario = respuesta.context["movimiento_form"]
        self.assertEqual(formulario["lote"].value(), lote.pk)
        self.assertEqual(respuesta.context["tipo_movimiento"], "traslado")
