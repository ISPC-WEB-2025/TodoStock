from pathlib import Path
from django.test import TestCase
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status
from usuarios.models import Usuario, Role
from .models import (
    Categoria,
    Producto,
    Sucursal,
    Proveedor,
    ProductoProveedor,
    StockSucursal,
    Movimiento,
)


class ProductosStockLazyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        backend_dir = Path(__file__).resolve().parent.parent
        scripts = ["01_estructura.sql", "02_movimiento.sql"]

        with connection.cursor() as cursor:
            for script_name in scripts:
                sql_path = backend_dir / "scripts" / script_name
                if sql_path.exists():
                    with open(sql_path, "r", encoding="utf-8") as f:
                        for stmt in f.read().split(";"):
                            stmt = stmt.strip()
                            if (
                                stmt
                                and not stmt.upper().startswith("DROP TABLE")
                                and not stmt.upper().startswith("CREATE DATABASE")
                                and not stmt.upper().startswith("USE ")
                            ):
                                try:
                                    cursor.execute(stmt)
                                except Exception:
                                    pass

    def setUp(self):
        self.client = APIClient()
        self.role_admin, _ = Role.objects.get_or_create(nombre="ADMINISTRADOR")
        self.role_emp, _ = Role.objects.get_or_create(nombre="EMPLEADO")

        self.admin_user, _ = Usuario.objects.get_or_create(
            email="admin_lazy@ejemplo.com",
            defaults={
                "nombre": "Admin Lazy",
                "dni": 22334455,
                "fecha_nacimiento": "1990-01-01",
                "rol": self.role_admin,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        self.empleado_user, _ = Usuario.objects.get_or_create(
            email="empleado_lazy@ejemplo.com",
            defaults={
                "nombre": "Empleado Lazy",
                "dni": 22334456,
                "fecha_nacimiento": "1992-05-05",
                "rol": self.role_emp,
                "is_staff": False,
                "is_superuser": False,
            },
        )
        self.client.force_authenticate(user=self.admin_user)

        self.categoria = Categoria.objects.create(nombre="Aberturas Lazy")
        self.suc_central = Sucursal.objects.create(
            nombre="Casa Central Lazy",
            direccion="Av. Industrial 100",
            es_central=True,
        )
        self.suc_destino = Sucursal.objects.create(
            nombre="Local Carlos Paz",
            direccion="Av. San Martín 500",
            es_central=False,
        )
        self.proveedor = Proveedor.objects.create(
            nombre="Proveedor Test SRL",
            cuit="30-99887766-1",
            telefono="351-0000000",
            email="prov@ejemplo.com",
            direccion="Ruta 9 Km 5",
        )

    def test_creacion_producto_no_crea_stock_sucursal(self):
        """Al crear un producto con sucursales existentes, no debe generar filas 0/0 en StockSucursal."""
        resp = self.client.post(
            "/api/inventario/productos/",
            {
                "nombre": "Ventana Corrediza",
                "codigo": "VENT-001",
                "precio_venta": "50000.00",
                "stock_min_global": 8,
                "id_cat": self.categoria.id_cat,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        prod_id = resp.data["id_art"]
        self.assertFalse(StockSucursal.objects.filter(id_art_id=prod_id).exists())

    def test_creacion_sucursal_no_crea_stock_sucursal(self):
        """Al crear una sucursal con productos existentes, no debe generar filas 0/0 en StockSucursal."""
        prod = Producto.objects.create(
            nombre="Puerta Placa",
            codigo="PUE-001",
            precio_venta=35000,
            stock_min_global=4,
            id_cat=self.categoria,
        )
        resp = self.client.post(
            "/api/inventario/sucursales/",
            {"nombre": "Sucursal Nueva", "direccion": "Calle Nueva 123"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        suc_id = resp.data["id_suc"]
        self.assertFalse(
            StockSucursal.objects.filter(id_suc_id=suc_id, id_art=prod).exists()
        )

    def test_entrada_crea_stock_heredando_stock_min_global(self):
        """Una Entrada sobre sede sin fila previa debe crear StockSucursal con stock_min = stock_min_global."""
        prod = Producto.objects.create(
            nombre="Perfil Aluminio 60mm",
            codigo="PER-60",
            precio_venta=15000,
            stock_min_global=12,
            id_cat=self.categoria,
        )
        resp = self.client.post(
            "/api/inventario/movimientos/",
            {
                "tipo": "Entrada",
                "id_art": prod.id_art,
                "id_suc": self.suc_central.id_suc,
                "id_prov": self.proveedor.id_prov,
                "cantidad": 25,
                "motivo": "Compra inicial",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        stock = StockSucursal.objects.get(id_art=prod, id_suc=self.suc_central)
        self.assertEqual(stock.cantidad_stock, 25)
        self.assertEqual(stock.stock_min, 12)

    def test_entrada_en_fila_existente_respeta_stock_min_previo(self):
        """Una Entrada sobre fila ya existente con stock_min personalizado debe respetar ese valor."""
        prod = Producto.objects.create(
            nombre="Motor 40Nm",
            codigo="MOT-40",
            precio_venta=70000,
            stock_min_global=10,
            id_cat=self.categoria,
        )
        StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=5, stock_min=3
        )
        resp = self.client.post(
            "/api/inventario/movimientos/",
            {
                "tipo": "Entrada",
                "id_art": prod.id_art,
                "id_suc": self.suc_central.id_suc,
                "cantidad": 10,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        stock = StockSucursal.objects.get(id_art=prod, id_suc=self.suc_central)
        self.assertEqual(stock.cantidad_stock, 15)
        self.assertEqual(stock.stock_min, 3)

    def test_traslado_a_sucursal_sin_fila_previa_hereda_stock_min_global(self):
        """Regresión caso Local Carlos Paz: traslado a sucursal nueva crea fila heredando stock_min_global."""
        prod = Producto.objects.create(
            nombre="Cortina Enrollar 2x2",
            codigo="COR-202",
            precio_venta=45000,
            stock_min_global=5,
            id_cat=self.categoria,
        )
        StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=20, stock_min=5
        )
        self.assertFalse(
            StockSucursal.objects.filter(id_art=prod, id_suc=self.suc_destino).exists()
        )

        resp = self.client.post(
            "/api/inventario/movimientos/",
            {
                "tipo": "Traslado",
                "id_art": prod.id_art,
                "id_suc": self.suc_central.id_suc,
                "id_suc_destino": self.suc_destino.id_suc,
                "cantidad": 10,
                "motivo": "Apertura sede",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        stock_dest = StockSucursal.objects.get(id_art=prod, id_suc=self.suc_destino)
        self.assertEqual(stock_dest.cantidad_stock, 10)
        self.assertEqual(stock_dest.stock_min, 5)

    def test_delete_producto_recien_creado_y_reutilizacion_sku(self):
        """Un producto recién creado sin movimientos ni stock puede eliminarse y libera su SKU."""
        payload = {
            "nombre": "Producto Efímero",
            "codigo": "SKU-EFIMERO",
            "precio_venta": "1200.00",
            "stock_min_global": 2,
            "id_cat": self.categoria.id_cat,
        }
        resp_create = self.client.post("/api/inventario/productos/", payload, format="json")
        self.assertEqual(resp_create.status_code, status.HTTP_201_CREATED)
        prod_id = resp_create.data["id_art"]

        resp_del = self.client.delete(f"/api/inventario/productos/{prod_id}/")
        self.assertEqual(resp_del.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Producto.objects.filter(pk=prod_id).exists())

        # Verificar que el código SKU quedó libre para reutilizarse
        resp_recreate = self.client.post("/api/inventario/productos/", payload, format="json")
        self.assertEqual(resp_recreate.status_code, status.HTTP_201_CREATED)

    def test_delete_producto_sin_movimientos_limpia_stock_cero_y_producto_proveedor(self):
        """Si no tiene stock > 0 ni movimientos, limpia StockSucursal en 0 y ProductoProveedor y borra el producto."""
        prod = Producto.objects.create(
            nombre="Producto Con Enlace",
            codigo="SKU-ENLACE",
            precio_venta=2500,
            id_cat=self.categoria,
        )
        StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=0, stock_min=5
        )
        ProductoProveedor.objects.create(
            id_art=prod, id_prov=self.proveedor, precio_costo=1800
        )

        resp = self.client.delete(f"/api/inventario/productos/{prod.id_art}/")
        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Producto.objects.filter(pk=prod.id_art).exists())
        self.assertFalse(StockSucursal.objects.filter(id_art_id=prod.id_art).exists())
        self.assertFalse(ProductoProveedor.objects.filter(id_art_id=prod.id_art).exists())

    def test_delete_producto_inexistente_retorna_404(self):
        """Eliminar un ID de producto inexistente debe devolver 404, nunca 500."""
        resp = self.client.delete("/api/inventario/productos/999999/")
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_delete_producto_con_stock_activo_retorna_400(self):
        """No permite eliminar un producto si posee existencias de stock > 0."""
        prod = Producto.objects.create(
            nombre="Producto Con Stock",
            codigo="SKU-STOCK",
            precio_venta=3000,
            id_cat=self.categoria,
        )
        StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=4, stock_min=1
        )

        resp = self.client.delete(f"/api/inventario/productos/{prod.id_art}/")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("existencias de stock activas", resp.data["error"])
        self.assertTrue(Producto.objects.filter(pk=prod.id_art).exists())

    def test_delete_producto_con_stock_y_movimientos_prioriza_error_stock(self):
        """Si tiene stock > 0 y movimientos a la vez, debe priorizar el error de existencias activas (orden fijo)."""
        prod = Producto.objects.create(
            nombre="Producto Mixto",
            codigo="SKU-MIXTO",
            precio_venta=4000,
            id_cat=self.categoria,
        )
        StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=5, stock_min=2
        )
        Movimiento.objects.create(
            tipo="Entrada",
            fecha_hora=timezone.now(),
            stock_previo=0,
            cantidad=5,
            id_art=prod,
            id_suc=self.suc_central,
        )

        resp = self.client.delete(f"/api/inventario/productos/{prod.id_art}/")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("existencias de stock activas", resp.data["error"])
        self.assertTrue(Producto.objects.filter(pk=prod.id_art).exists())

    def test_delete_producto_con_historial_movimientos_retorna_400_sin_efectos_parciales(self):
        """Con stock en 0 y movimientos históricos, rechaza con 400 (#322) sin borrar StockSucursal ni ProductoProveedor."""
        prod = Producto.objects.create(
            nombre="Producto Histórico",
            codigo="SKU-HIST",
            precio_venta=5500,
            id_cat=self.categoria,
        )
        stock = StockSucursal.objects.create(
            id_art=prod, id_suc=self.suc_central, cantidad_stock=0, stock_min=2
        )
        enlace = ProductoProveedor.objects.create(
            id_art=prod, id_prov=self.proveedor, precio_costo=3500
        )
        Movimiento.objects.create(
            tipo="Salida",
            fecha_hora=timezone.now(),
            stock_previo=1,
            cantidad=1,
            id_art=prod,
            id_suc=self.suc_central,
        )

        resp = self.client.delete(f"/api/inventario/productos/{prod.id_art}/")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("movimientos de inventario históricos", resp.data["error"])
        self.assertIn("#322", resp.data["error"])
        # Cero efectos parciales
        self.assertTrue(Producto.objects.filter(pk=prod.id_art).exists())
        self.assertTrue(StockSucursal.objects.filter(pk=stock.pk).exists())
        self.assertTrue(ProductoProveedor.objects.filter(pk=enlace.pk).exists())

    def test_delete_producto_empleado_retorna_403(self):
        """Un usuario con rol EMPLEADO recibe 403 Forbidden al intentar eliminar un producto."""
        prod = Producto.objects.create(
            nombre="Producto Protegido Rol",
            codigo="SKU-ROL",
            precio_venta=1000,
            id_cat=self.categoria,
        )
        self.client.force_authenticate(user=self.empleado_user)

        resp = self.client.delete(f"/api/inventario/productos/{prod.id_art}/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Producto.objects.filter(pk=prod.id_art).exists())
