"""
Pruebas funcionales automatizadas de los principales casos de uso del inventario.

Ejecutar desde la raíz del proyecto:
    python manage.py test inventario.pruebas_funcionales

Django crea una base de datos de prueba aislada para estas pruebas.
"""

from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from cuentas.models import Cuenta, IntentoInicioSesion
from .models import Categoria, Entrada, Lote, Producto, Salida, UnidadMedida


class BasePruebasFuncionales(TestCase):
    def setUp(self):
        usuario = get_user_model().objects.create_user(
            username="responsable-funcional",
            email="responsable-funcional@example.com",
            is_staff=True,
            is_superuser=True,
        )
        Cuenta.objects.create(
            usuario=usuario,
            correo=usuario.email,
            correo_verificado=True,
        )
        self.responsable = usuario
        self.client.force_login(usuario)
        self.categoria = Categoria.objects.create(nombre="Categoría funcional")
        self.unidad = UnidadMedida.objects.create(
            nombre="Unidad funcional",
            simbolo="ud",
        )

    def crear_producto(self, codigo="FUNC-PROD-001", nombre="Producto funcional"):
        return Producto.objects.create(
            codigo=codigo,
            nombre=nombre,
            categoria=self.categoria,
            unidad_medida=self.unidad,
        )

    def crear_lote(
        self,
        producto,
        identificador="FUNC-LOTE-001",
        existencias=5,
        ubicacion=Lote.Ubicacion.TIENDA,
        fecha_vencimiento=None,
    ):
        return Lote.objects.create(
            producto=producto,
            identificador=identificador,
            existencias=existencias,
            ubicacion=ubicacion,
            fecha_vencimiento=fecha_vencimiento,
        )


# 1. Productos: registrar, consultar, editar y desactivar conservando movimientos.
class ProductosFuncionalesTests(BasePruebasFuncionales):
    def datos_producto(self, **cambios):
        datos = {
            "codigo": "FUNC-PROD-002",
            "nombre": "Producto nuevo funcional",
            "categoria": self.categoria.pk,
            "unidad_medida": self.unidad.pk,
            "esta_activo": "on",
        }
        datos.update(cambios)
        return datos

    def test_registra_y_consulta_producto(self):
        respuesta = self.client.post(
            reverse("producto_create"),
            self.datos_producto(),
        )

        self.assertRedirects(respuesta, reverse("producto_list"))
        listado = self.client.get(
            reverse("producto_list"),
            {"q": "FUNC-PROD-002"},
        )
        self.assertEqual(listado.status_code, 200)
        self.assertContains(listado, "Producto nuevo funcional")
        self.assertEqual(Producto.objects.filter(codigo="FUNC-PROD-002").count(), 1)

    def test_rechaza_codigo_duplicado(self):
        producto = self.crear_producto()

        respuesta = self.client.post(
            reverse("producto_create"),
            self.datos_producto(codigo=producto.codigo),
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("codigo", respuesta.context["form"].errors)
        self.assertEqual(Producto.objects.filter(codigo=producto.codigo).count(), 1)

    def test_edita_producto_existente(self):
        producto = self.crear_producto()

        respuesta = self.client.post(
            reverse("producto_update", args=[producto.pk]),
            self.datos_producto(
                codigo=producto.codigo,
                nombre="Producto actualizado",
            ),
        )

        self.assertRedirects(respuesta, reverse("producto_list"))
        producto.refresh_from_db()
        self.assertEqual(producto.nombre, "Producto actualizado")
        self.assertEqual(Producto.objects.count(), 1)

    def test_desactiva_producto_sin_eliminar_movimientos(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto)
        entrada = Entrada.objects.create(
            producto=producto,
            lote=lote,
            cantidad=2,
            motivo=Entrada.Motivo.COMPRA,
            responsable=self.responsable,
        )

        respuesta = self.client.post(
            reverse("producto_desactivar", args=[producto.pk]),
        )

        self.assertRedirects(respuesta, reverse("producto_list"))
        producto.refresh_from_db()
        self.assertFalse(producto.esta_activo)
        self.assertTrue(Entrada.objects.filter(pk=entrada.pk).exists())
        self.assertTrue(Producto.objects.filter(pk=producto.pk).exists())


class CategoriasFuncionalesTests(BasePruebasFuncionales):
    def test_crea_categoria_y_conserva_filtros_del_listado(self):
        self.crear_producto(codigo="RIZOS-CATEGORIA-001", nombre="Crema para rizos")
        url = f"{reverse('producto_list')}?q=Crema&estado=sin_stock"

        respuesta = self.client.post(
            reverse("categoria_create"),
            {"nombre": "Tratamientos", "next": url},
        )

        self.assertRedirects(respuesta, url, fetch_redirect_response=False)
        self.assertEqual(Categoria.objects.filter(nombre="Tratamientos").count(), 1)
        listado = self.client.get(url)
        self.assertContains(listado, "Categoría creada exitosamente.")
        self.assertContains(listado, "Tratamientos")
        self.assertContains(listado, "Crema para rizos")
        self.assertContains(listado, 'name="q"')

        formulario_producto = self.client.get(reverse("producto_create"))
        self.assertContains(formulario_producto, "Tratamientos")

    def test_rechaza_categoria_vacia_y_muestra_mensaje_de_validacion(self):
        respuesta = self.client.post(
            reverse("categoria_create"),
            {"nombre": "   ", "next": reverse("producto_list")},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("nombre", respuesta.context["form"].errors)
        self.assertContains(respuesta, "No se pudo crear la categoría.")
        self.assertEqual(Categoria.objects.count(), 1)

    def test_rechaza_categoria_duplicada_sin_importar_mayusculas(self):
        respuesta = self.client.post(
            reverse("categoria_create"),
            {"nombre": self.categoria.nombre.upper()},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("nombre", respuesta.context["form"].errors)
        self.assertContains(respuesta, "No se pudo crear la categoría.")
        self.assertEqual(Categoria.objects.count(), 1)


# 2. Existencias: consultar stock total, ubicaciones y estado del producto.
class ExistenciasFuncionalesTests(BasePruebasFuncionales):
    def test_muestra_stock_total_y_desglose_por_ubicacion(self):
        producto = self.crear_producto()
        self.crear_lote(
            producto,
            identificador="FUNC-TIENDA-001",
            existencias=4,
            ubicacion=Lote.Ubicacion.TIENDA,
        )
        self.crear_lote(
            producto,
            identificador="FUNC-PELU-001",
            existencias=6,
            ubicacion=Lote.Ubicacion.PELUQUERIA,
        )

        respuesta = self.client.get(reverse("inventario"))
        producto.refresh_from_db()

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(producto.stock, 10)
        self.assertEqual(producto.estado, Producto.Estado.DISPONIBLE)
        self.assertEqual(respuesta.context["productos_tienda"][0].stock_tienda, 4)
        self.assertEqual(respuesta.context["productos_peluqueria"][0].stock_peluqueria, 6)
        self.assertEqual(
            respuesta.context["resumen_general"]["unidades_disponibles"],
            10,
        )

    def test_calcula_estados_sin_stock_bajo_y_disponible(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=0)

        producto.refresh_from_db()
        self.assertEqual(producto.estado, Producto.Estado.SIN_STOCK)

        lote.existencias = 9
        lote.save()
        producto.refresh_from_db()
        self.assertEqual(producto.estado, Producto.Estado.STOCK_BAJO)

        lote.existencias = 10
        lote.save()
        producto.refresh_from_db()
        self.assertEqual(producto.estado, Producto.Estado.DISPONIBLE)


# 3. Entradas: registrar movimiento, incrementar lote y validar datos.
class EntradasFuncionalesTests(BasePruebasFuncionales):
    def test_registra_entrada_y_actualiza_stock_e_historial(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto)
        inicio = timezone.now()

        respuesta = self.client.post(
            reverse("movimientos"),
            {
                "tipo": "entrada",
                "submission_key": uuid4(),
                "producto": producto.pk,
                "lote": lote.pk,
                "cantidad": "3",
                "motivo": Entrada.Motivo.COMPRA,
            },
        )
        fin = timezone.now()

        self.assertRedirects(respuesta, reverse("movimientos"))
        entrada = Entrada.objects.get()
        lote.refresh_from_db()
        producto.refresh_from_db()
        self.assertEqual(entrada.producto, producto)
        self.assertEqual(entrada.lote, lote)
        self.assertEqual(entrada.cantidad, 3)
        self.assertEqual(entrada.motivo, Entrada.Motivo.COMPRA)
        self.assertEqual(entrada.responsable, self.responsable)
        self.assertGreaterEqual(entrada.fecha, inicio)
        self.assertLessEqual(entrada.fecha, fin)
        self.assertEqual(lote.existencias, 8)
        self.assertEqual(producto.stock, 8)

        historial = self.client.get(
            reverse("historial_movimientos"),
            {"tipo": "entrada", "producto": producto.pk},
        )
        movimientos = list(historial.context["page_obj"].object_list)
        self.assertEqual(len(movimientos), 1)
        self.assertEqual(movimientos[0]["tipo"], "Entrada")
        self.assertEqual(movimientos[0]["cantidad"], 3)

    def test_rechaza_cantidades_invalidas_sin_cambiar_stock(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto)

        for cantidad in ("", "0", "-1", "1.5"):
            with self.subTest(cantidad=cantidad):
                respuesta = self.client.post(
                    reverse("movimientos"),
                    {
                        "tipo": "entrada",
                        "submission_key": uuid4(),
                        "producto": producto.pk,
                        "lote": lote.pk,
                        "cantidad": cantidad,
                        "motivo": Entrada.Motivo.COMPRA,
                    },
                )

                self.assertRedirects(respuesta, reverse("movimientos"))
                lote.refresh_from_db()
                producto.refresh_from_db()
                self.assertEqual(lote.existencias, 5)
                self.assertEqual(producto.stock, 5)
                self.assertEqual(Entrada.objects.count(), 0)

    def test_rechaza_lote_que_pertenece_a_otro_producto(self):
        producto = self.crear_producto()
        otro_producto = self.crear_producto(
            codigo="FUNC-PROD-002",
            nombre="Otro producto funcional",
        )
        lote_ajeno = self.crear_lote(
            otro_producto,
            identificador="FUNC-LOTE-AJENO",
        )

        respuesta = self.client.post(
            reverse("movimientos"),
            {
                "tipo": "entrada",
                "submission_key": uuid4(),
                "producto": producto.pk,
                "lote": lote_ajeno.pk,
                "cantidad": "1",
                "motivo": Entrada.Motivo.COMPRA,
            },
        )

        self.assertRedirects(respuesta, reverse("movimientos"))
        self.assertEqual(Entrada.objects.count(), 0)
        lote_ajeno.refresh_from_db()
        self.assertEqual(lote_ajeno.existencias, 5)


# 4. Salidas: registrar movimiento, descontar stock y evitar saldo negativo.
class SalidasFuncionalesTests(BasePruebasFuncionales):
    def test_registra_salida_con_fecha_y_conserva_historial(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=10)
        inicio = timezone.now()

        respuesta = self.client.post(
            reverse("movimientos"),
            {
                "tipo": "salida",
                "submission_key": uuid4(),
                "producto": producto.pk,
                "lote": lote.pk,
                "cantidad": "3",
                "motivo": Salida.Motivo.VENTA,
            },
        )
        fin = timezone.now()

        self.assertRedirects(respuesta, reverse("movimientos"))
        salida = Salida.objects.get()
        lote.refresh_from_db()
        producto.refresh_from_db()
        self.assertEqual(salida.producto, producto)
        self.assertEqual(salida.lote, lote)
        self.assertEqual(salida.cantidad, 3)
        self.assertEqual(salida.motivo, Salida.Motivo.VENTA)
        self.assertEqual(salida.responsable, self.responsable)
        self.assertGreaterEqual(salida.fecha, inicio)
        self.assertLessEqual(salida.fecha, fin)
        self.assertEqual(lote.existencias, 7)
        self.assertEqual(producto.stock, 7)

        historial = self.client.get(
            reverse("historial_movimientos"),
            {"tipo": "salida", "producto": producto.pk},
        )
        movimientos = list(historial.context["page_obj"].object_list)
        self.assertEqual(len(movimientos), 1)
        self.assertEqual(movimientos[0]["tipo"], "Salida")
        self.assertEqual(movimientos[0]["cantidad"], 3)

    def test_rechaza_salida_superior_al_stock_sin_modificar_existencias(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=10)

        respuesta = self.client.post(
            reverse("movimientos"),
            {
                "tipo": "salida",
                "submission_key": uuid4(),
                "producto": producto.pk,
                "lote": lote.pk,
                "cantidad": "11",
                "motivo": Salida.Motivo.VENTA,
            },
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("cantidad", respuesta.context["salida_form"].errors)
        lote.refresh_from_db()
        producto.refresh_from_db()
        self.assertEqual(lote.existencias, 10)
        self.assertEqual(producto.stock, 10)
        self.assertEqual(Salida.objects.count(), 0)

    def test_rechaza_cantidad_invalida_y_lote_ajeno(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=10)
        otro_producto = self.crear_producto(
            codigo="FUNC-PROD-002",
            nombre="Otro producto funcional",
        )
        lote_ajeno = self.crear_lote(
            otro_producto,
            identificador="FUNC-LOTE-AJENO",
        )

        for cantidad in ("", "0", "-1", "1.5"):
            with self.subTest(cantidad=cantidad):
                respuesta = self.client.post(
                    reverse("movimientos"),
                    {
                        "tipo": "salida",
                        "submission_key": uuid4(),
                        "producto": producto.pk,
                        "lote": lote.pk,
                        "cantidad": cantidad,
                        "motivo": Salida.Motivo.VENTA,
                    },
                )
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn("cantidad", respuesta.context["salida_form"].errors)
                self.assertEqual(Salida.objects.count(), 0)

        respuesta = self.client.post(
            reverse("movimientos"),
            {
                "tipo": "salida",
                "submission_key": uuid4(),
                "producto": producto.pk,
                "lote": lote_ajeno.pk,
                "cantidad": "1",
                "motivo": Salida.Motivo.VENTA,
            },
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("lote", respuesta.context["salida_form"].errors)
        lote.refresh_from_db()
        lote_ajeno.refresh_from_db()
        self.assertEqual(lote.existencias, 10)
        self.assertEqual(lote_ajeno.existencias, 5)
        self.assertEqual(Salida.objects.count(), 0)


# 5. Lotes: varios lotes, identificador único, cantidad entera y vencimiento.
class LotesFuncionalesTests(BasePruebasFuncionales):
    def setUp(self):
        super().setUp()
        self.producto = self.crear_producto()

    def datos_lote(self, **cambios):
        datos = {
            "producto": self.producto.pk,
            "ubicacion": Lote.Ubicacion.TIENDA,
            "identificador": "FUNC-LOTE-CREADO",
            "existencias": "4",
            "fecha_vencimiento": "",
        }
        datos.update(cambios)
        return datos

    def test_registra_varios_lotes_consultables_y_fecha_opcional(self):
        primera = self.client.post(
            reverse("lotes_create"),
            self.datos_lote(),
        )
        segunda = self.client.post(
            reverse("lotes_create"),
            self.datos_lote(
                identificador="FUNC-LOTE-SEGUNDO",
                existencias="6",
                fecha_vencimiento=(
                    timezone.localdate() + timedelta(days=30)
                ).isoformat(),
            ),
        )

        self.assertRedirects(primera, reverse("lotes"))
        self.assertRedirects(segunda, reverse("lotes"))
        lotes = Lote.objects.filter(producto=self.producto)
        self.assertEqual(lotes.count(), 2)
        self.assertIsNone(lotes.get(identificador="FUNC-LOTE-CREADO").fecha_vencimiento)
        self.assertIsNotNone(lotes.get(identificador="FUNC-LOTE-SEGUNDO").fecha_vencimiento)

        consulta = self.client.get(
            reverse("lotes"),
            {"q": self.producto.nombre},
        )
        self.assertEqual(consulta.status_code, 200)
        self.assertEqual(len(consulta.context["lotes"]), 2)

    def test_rechaza_identificador_repetido_y_existencias_invalidas(self):
        self.client.post(reverse("lotes_create"), self.datos_lote())

        duplicado = self.client.post(
            reverse("lotes_create"),
            self.datos_lote(identificador="func-lote-creado"),
        )
        decimal = self.client.post(
            reverse("lotes_create"),
            self.datos_lote(
                identificador="FUNC-LOTE-DECIMAL",
                existencias="2.5",
            ),
        )
        negativo = self.client.post(
            reverse("lotes_create"),
            self.datos_lote(
                identificador="FUNC-LOTE-NEGATIVO",
                existencias="-1",
            ),
        )

        self.assertEqual(duplicado.status_code, 200)
        self.assertIn("identificador", duplicado.context["form"].errors)
        self.assertEqual(decimal.status_code, 200)
        self.assertIn("existencias", decimal.context["form"].errors)
        self.assertEqual(negativo.status_code, 200)
        self.assertIn("existencias", negativo.context["form"].errors)
        self.assertEqual(Lote.objects.filter(producto=self.producto).count(), 1)


# 6. Alertas: identificar vencidos, próximos, vigentes y consultar sus datos.
class AlertasFuncionalesTests(BasePruebasFuncionales):
    def test_clasifica_lotes_y_permite_filtrar_por_estado(self):
        hoy = timezone.localdate()
        producto = self.crear_producto()
        fechas = {
            "FUNC-VENCIDO": hoy - timedelta(days=1),
            "FUNC-HOY": hoy,
            "FUNC-3-MESES": hoy + timedelta(days=30),
            "FUNC-5-MESES": hoy + timedelta(days=120),
            "FUNC-VIGENTE": hoy + timedelta(days=180),
        }
        for identificador, vencimiento in fechas.items():
            self.crear_lote(
                producto,
                identificador=identificador,
                existencias=2,
                fecha_vencimiento=vencimiento,
            )

        respuesta = self.client.get(reverse("alertas"))
        lotes = {
            lote.identificador: lote
            for lote in respuesta.context["lotes"]
        }

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(lotes["FUNC-VENCIDO"].estado_etiqueta, "Vencido")
        self.assertEqual(lotes["FUNC-HOY"].estado_etiqueta, "Vence hoy")
        self.assertEqual(
            lotes["FUNC-3-MESES"].estado_etiqueta,
            "Por vencer · dentro de 3 meses",
        )
        self.assertEqual(
            lotes["FUNC-5-MESES"].estado_etiqueta,
            "Por vencer · entre 3 y 5 meses",
        )
        self.assertNotIn("FUNC-VIGENTE", lotes)
        self.assertContains(respuesta, producto.nombre)
        self.assertContains(respuesta, "FUNC-VENCIDO")
        self.assertContains(
            respuesta,
            fechas["FUNC-VENCIDO"].strftime("%d/%m/%Y"),
        )

        vigente = self.client.get(
            reverse("alertas"),
            {"estado": "vigente", "q": "FUNC-VIGENTE"},
        )
        self.assertEqual(
            [lote.identificador for lote in vigente.context["lotes"]],
            ["FUNC-VIGENTE"],
        )

    def test_consulta_lote_sin_fecha_de_vencimiento(self):
        producto = self.crear_producto()
        lote = self.crear_lote(
            producto,
            identificador="FUNC-SIN-FECHA",
            existencias=2,
        )

        respuesta = self.client.get(
            reverse("alertas"),
            {"estado": "sin_fecha", "q": lote.identificador},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context["lotes"]), 1)
        self.assertEqual(
            respuesta.context["lotes"][0].estado_etiqueta,
            "Sin fecha de vencimiento",
        )


# 7. Historial: consultar entradas/salidas, responsable, filtros y paginación.
class HistorialFuncionalTests(BasePruebasFuncionales):
    def test_muestra_datos_de_entradas_y_salidas_y_aplica_filtros(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=10)
        entrada = Entrada.objects.create(
            producto=producto,
            lote=lote,
            cantidad=2,
            motivo=Entrada.Motivo.COMPRA,
            responsable=self.responsable,
        )
        salida = Salida(
            producto=producto,
            lote=lote,
            cantidad=3,
            motivo=Salida.Motivo.VENTA,
            responsable=self.responsable,
        )
        salida.save()

        respuesta = self.client.get(
            reverse("historial_movimientos"),
            {"producto": producto.pk, "lote": lote.pk},
        )
        movimientos = list(respuesta.context["page_obj"].object_list)
        por_tipo = {movimiento["tipo"]: movimiento for movimiento in movimientos}

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(set(por_tipo), {"Entrada", "Salida"})
        for tipo, cantidad in (("Entrada", 2), ("Salida", 3)):
            movimiento = por_tipo[tipo]
            self.assertEqual(movimiento["cantidad"], cantidad)
            self.assertEqual(movimiento["producto_texto"], producto.nombre)
            self.assertEqual(movimiento["lote_texto"], lote.identificador)
            self.assertEqual(movimiento["responsable_texto"], self.responsable.username)
            self.assertIsNotNone(movimiento["fecha"])
        self.assertTrue(Entrada.objects.filter(pk=entrada.pk).exists())

        solo_salidas = self.client.get(
            reverse("historial_movimientos"),
            {"tipo": "salida", "producto": producto.pk},
        )
        self.assertEqual(solo_salidas.context["total_movimientos"], 1)
        self.assertEqual(solo_salidas.context["page_obj"][0]["tipo"], "Salida")

    def test_permite_consultar_movimientos_anteriores_en_otra_pagina(self):
        producto = self.crear_producto()
        lote = self.crear_lote(producto, existencias=0)
        for _ in range(26):
            Entrada.objects.create(
                producto=producto,
                lote=lote,
                cantidad=1,
                motivo=Entrada.Motivo.COMPRA,
                responsable=self.responsable,
            )

        respuesta = self.client.get(
            reverse("historial_movimientos"),
            {"producto": producto.pk, "page": 2},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["total_movimientos"], 26)
        self.assertEqual(respuesta.context["page_obj"].number, 2)
        self.assertEqual(len(respuesta.context["page_obj"]), 1)


# 8. Inicio de sesión: credenciales, bloqueo, acceso protegido y cierre.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"],
)
class AutenticacionFuncionalTests(TestCase):
    password = "ClaveFuncional2026!"

    def crear_cuenta(self, activa=True, correo_verificado=True):
        usuario = get_user_model().objects.create_user(
            username="usuario-funcional",
            email="usuario-funcional@example.com",
            password=self.password,
        )
        cuenta = Cuenta.objects.create(
            usuario=usuario,
            correo=usuario.email,
            activa=activa,
            correo_verificado=correo_verificado,
        )
        return cuenta

    def test_acceso_con_credenciales_validas_y_logout(self):
        cuenta = self.crear_cuenta()
        cuenta.usuario.groups.add(Group.objects.get(name="ADMIN_SYS"))

        respuesta = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )

        self.assertContains(
            respuesta,
            "Acceso concedido. Redirigiendo al panel principal...",
        )
        self.assertEqual(
            self.client.session["_auth_user_id"],
            str(cuenta.usuario_id),
        )
        pagina_interna = self.client.get(reverse("inventario"))
        self.assertEqual(pagina_interna.status_code, 200)

        logout = self.client.post(reverse("logout"))
        self.assertRedirects(logout, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)
        pagina_cerrada = self.client.get(reverse("inventario"))
        self.assertRedirects(
            pagina_cerrada,
            f"{reverse('login')}?next={reverse('inventario')}",
        )

    def test_rechaza_credenciales_invalidas_cuenta_inactiva_o_no_verificada(self):
        cuenta = self.crear_cuenta()
        incorrecta = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": "ContraseñaIncorrecta2026!"},
        )
        self.assertContains(incorrecta, "Usuario o contraseña incorrectos.")
        self.assertNotIn("_auth_user_id", self.client.session)

        cuenta.activa = False
        cuenta.save(update_fields=("activa",))
        inactiva = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )
        self.assertContains(
            inactiva,
            "Su cuenta se encuentra inactiva. Contacte al administrador.",
        )

        cuenta.activa = True
        cuenta.correo_verificado = False
        cuenta.save(update_fields=("activa", "correo_verificado"))
        no_verificada = self.client.post(
            reverse("login"),
            {"email": cuenta.correo, "password": self.password},
        )
        self.assertContains(no_verificada, "Confirma la propiedad de tu correo")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_campos_vacios_y_quinto_intento_fallido_muestran_errores(self):
        vacios = self.client.post(
            reverse("login"),
            {"email": "", "password": ""},
        )
        self.assertContains(vacios, "Debe completar todos los campos obligatorios.")
        self.assertEqual(
            IntentoInicioSesion.objects.order_by("-fecha").first().resultado,
            IntentoInicioSesion.Resultado.CAMPOS_VACIOS,
        )

        cuenta = self.crear_cuenta()
        for _ in range(5):
            respuesta = self.client.post(
                reverse("login"),
                {"email": cuenta.correo, "password": "ContraseñaIncorrecta2026!"},
            )

        self.assertContains(respuesta, "Cuenta ha sido bloqueada temporalmente")
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.intentos_fallidos, 5)
        self.assertTrue(cuenta.esta_bloqueada())

    def test_restringe_vistas_internas_a_usuarios_no_autenticados(self):
        respuesta = self.client.get(reverse("inventario"))

        self.assertRedirects(
            respuesta,
            f"{reverse('login')}?next={reverse('inventario')}",
        )
