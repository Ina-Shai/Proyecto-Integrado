from django.test import TestCase

from .models import UnidadMedida


class UnidadesBaseTests(TestCase):
    def test_instalacion_nueva_tiene_unidades_basicas(self):
        simbolos = set(UnidadMedida.objects.values_list("simbolo", flat=True))
        self.assertTrue({"g", "kg", "ml", "l", "un"} <= simbolos)
