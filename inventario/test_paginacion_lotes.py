"""Lotes y Alertas se paginan: con miles de lotes, dibujarlos todos de una vez era lento en el servidor."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .testutils import crear_lote_con_stock, crear_producto, crear_usuario


class PaginacionDeLotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = crear_usuario("paginador")
        cls.producto = crear_producto("Mascarilla")
        # 30 lotes vencidos (alerta) y 5 vigentes.
        for i in range(30):
            crear_lote_con_stock(cls.producto, 2, cls.usuario, vence_en_dias=-(i + 1), codigo_fabricante=f"V{i:02d}")
        for i in range(5):
            crear_lote_con_stock(cls.producto, 2, cls.usuario, vence_en_dias=400 + i, codigo_fabricante=f"G{i:02d}")

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_lotes_muestra_25_por_pagina(self):
        r = self.client.get(reverse("lotes"))
        self.assertEqual(len(r.context["lotes"]), 25)
        self.assertEqual(r.context["page_obj"].paginator.count, 35)
        r2 = self.client.get(reverse("lotes"), {"page": 2})
        self.assertEqual(len(r2.context["lotes"]), 10)
        self.assertContains(r, "Siguiente")

    def test_lotes_filtra_por_estado_en_la_base(self):
        r = self.client.get(reverse("lotes"), {"estado": "vencido"})
        self.assertEqual(r.context["page_obj"].paginator.count, 30)
        r = self.client.get(reverse("lotes"), {"estado": "vigente"})
        self.assertEqual(r.context["page_obj"].paginator.count, 5)
        r = self.client.get(reverse("lotes"), {"estado": "sin_vencimiento"})
        self.assertEqual(r.context["page_obj"].paginator.count, 0)

    def test_los_filtros_se_conservan_al_cambiar_de_pagina(self):
        r = self.client.get(reverse("lotes"), {"estado": "vencido"})
        self.assertContains(r, "estado=vencido&amp;page=2".replace("&amp;", "&"))

    def test_alertas_pagina_pero_el_resumen_cuenta_todo(self):
        r = self.client.get(reverse("alertas"))
        self.assertEqual(len(r.context["lotes"]), 25)
        self.assertEqual(r.context["resumen"]["vencidos"], 30)
        r2 = self.client.get(reverse("alertas"), {"page": 2})
        self.assertEqual(len(r2.context["lotes"]), 5)
        self.assertTrue(all(l.alerta_tipo == "vencido" for l in r.context["lotes"]))

    def test_las_consultas_no_crecen_con_la_cantidad_de_lotes(self):
        self.client.get(reverse("lotes"))
        self.client.get(reverse("alertas"))
        with CaptureQueriesContext(connection) as antes:
            self.client.get(reverse("lotes"))
            self.client.get(reverse("alertas"))
        for i in range(30):
            crear_lote_con_stock(self.producto, 1, self.usuario, vence_en_dias=-(100 + i), codigo_fabricante=f"X{i:02d}")
        with CaptureQueriesContext(connection) as despues:
            self.client.get(reverse("lotes"))
            self.client.get(reverse("alertas"))
        self.assertEqual(len(antes), len(despues))
