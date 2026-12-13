# 0012 - Inicialización Lazy de Stock por Sucursal y Borrado Seguro de Productos

- **Estado**: `Aceptado`
- **Fecha**: 2026-12-13
- **Autor**: Equipo TodoStock
- **GitHub Issue**: [#332](https://github.com/ISPC-WEB-2025/TodoStock/issues/332) *(relacionada con [#322](https://github.com/ISPC-WEB-2025/TodoStock/issues/322))*
- **Spec**: [`specs/020-stock-lazy-y-borrado-productos.md`](../../specs/020-stock-lazy-y-borrado-productos.md)

---

## 1. Contexto

Hasta ahora, dos signals `post_save` en `Backend/inventario/models.py` (`auto_inicializar_stock_producto` y `auto_inicializar_stock_sucursal`) creaban automáticamente una fila vacía (`cantidad_stock = 0, stock_min = 0`) en `STOCK_SUCURSAL` para cada par `(Producto, Sucursal)` existente al crear un producto o una sucursal nueva.

Este diseño generaba tres problemas concretos:
1. **Bloqueo permanente de `DELETE /api/inventario/productos/{id}/`:** como `StockSucursal.id_art` tiene `on_delete=models.PROTECT` y `ProductoViewSet.destroy()` delegaba directo en `super().destroy()`, ningún producto podía eliminarse jamás mientras existiera al menos una sucursal, incluso si se había creado por error sin stock ni movimientos.
2. **Contaminación de umbrales mínimos:** las filas pre-creadas con `stock_min = 0` impedían que un `Traslado` posterior hacia una sucursal nueva aplicara `defaults={"stock_min": producto.stock_min_global}` al encontrar la fila ya existente (dejando `stock_min = 0` aun con existencias activas, como ocurrió en `Local Carlos Paz`).
3. **Desalineación en `Entrada`:** `MovimientoViewSet.create()` en la rama `Entrada` inicializaba `stock_min = 0` en lugar de `producto.stock_min_global`.

---

## 2. Decisión

1. **Inicialización *lazy* (bajo demanda) de `STOCK_SUCURSAL`:**
   - Se eliminan los signals `post_save` `auto_inicializar_stock_producto` y `auto_inicializar_stock_sucursal` en `Backend/inventario/models.py`.
   - Una sucursal solo tiene filas en `STOCK_SUCURSAL` para los productos que efectivamente recibió mediante `Entrada` o `Traslado`.
2. **Umbral inicial consistente y serialización concurrente en `MovimientoViewSet.create()`:**
   - Al iniciar `with transaction.atomic():`, se adquiere un lock pesimista sobre el producto mediante `Producto.objects.select_for_update().filter(pk=producto.pk).first()` (respondiendo `404` si fue eliminado concurrentemente), evitando condiciones de carrera entre `Entrada` nueva y `DELETE`.
   - En `Entrada`, `StockSucursal.objects.select_for_update().get_or_create(...)` inicializa `defaults={"cantidad_stock": 0, "stock_min": producto_locked.stock_min_global}` (sin sobrescribir el `stock_min` si la fila ya existía).
3. **Borrado físico seguro en `ProductoViewSet.destroy()`:**
   - Dentro de `with transaction.atomic():`, toma lock sobre `Producto` (`select_for_update().filter(...).first()` → `404` si `None`) y sobre sus filas de `StockSucursal`.
   - Evalúa validaciones en orden fijo:
     1. Si tiene `StockSucursal` con `cantidad_stock > 0` → `400 Bad Request` (existencias activas).
     2. Si tiene registros en `Movimiento` → `400 Bad Request` (historial de movimientos; la baja lógica queda pendiente para [#322](https://github.com/ISPC-WEB-2025/TodoStock/issues/322) / [ADR-0010](./0010-baja-logica-productos.md)).
   - Si no posee stock > 0 ni movimientos: elimina filas residuales de `StockSucursal` en `0` y enlaces `ProductoProveedor`, y ejecuta `producto.delete()` (`204 No Content`), liberando el `codigo` SKU. Conserva `except models.ProtectedError:` como fallback defensivo (`400`).

---

## 3. Consecuencias

### Positivas (+)
- **Eliminación limpia de productos sin historial:** los productos cargados por error o sin movimientos pueden borrarse físicamente (`204`), liberando su código SKU.
- **Umbrales locales coherentes:** tanto `Entrada` como `Traslado` heredan `producto.stock_min_global` al crear el registro de stock en una sede.
- **Métricas y listados sin ruido fantasma:** las sucursales nuevas inician limpias y solo muestran artículos que realmente operaron.
- **Sin cambios de esquema MySQL:** no requiere `ALTER TABLE` ni altera la compatibilidad con la app móvil.

### Negativas / Consecuencias Aceptadas (-)
1. **Pre-configuración de `stock_min` antes del primer ingreso:** `StockSucursalSerializer` mantiene `id_art` e `id_suc` como `read_only=True` (`StockSucursalViewSet` no admite `POST`), por lo que no es posible configurar un umbral mínimo personalizado por sede antes de que el producto reciba su primer `Entrada` o `Traslado`. Nace heredando `stock_min_global` y luego es editable vía `PATCH/PUT /api/inventario/stock/{id}/`.
2. **Cambio semántico en métricas de `SucursalSerializer`:** `total_articulos` y `articulos_sin_stock` dejan de representar el catálogo completo de la empresa en cada sede y pasan a representar **los productos que esa sede manejó/recibió y quedaron agotados en `0`** (no es una regresión sino el comportamiento esperado del modelo *lazy*).
3. **Productos con historial:** continúan sin poder eliminarse hasta implementar la baja lógica en [#322](https://github.com/ISPC-WEB-2025/TodoStock/issues/322) ([ADR-0010](./0010-baja-logica-productos.md)).

---

## 4. Notas Operativas sobre Datos Existentes (Limpieza Manual Segura)

> **Importante:** este procedimiento es manual y opcional. **No** debe guardarse en `Backend/scripts/` para evitar ejecuciones accidentales. Realizar **backup SQL completo** previo y probar primero en entorno local antes de ejecutar en producción (Alwaysdata / phpMyAdmin).

1. **Auditar filas fantasma en `STOCK_SUCURSAL` (no borra ningún `PRODUCTO`, solo filas con `cantidad_stock = 0` sin `MOVIMIENTO`s):**
   ```sql
   SELECT s.id_stock, s.id_art, p.codigo, p.nombre, s.id_suc, suc.nombre AS sucursal, s.cantidad_stock, s.stock_min
   FROM STOCK_SUCURSAL s
   JOIN PRODUCTO p ON p.id_art = s.id_art
   JOIN SUCURSAL suc ON suc.id_suc = s.id_suc
   WHERE s.cantidad_stock = 0
     AND NOT EXISTS (
       SELECT 1 FROM MOVIMIENTO m
       WHERE m.id_art = s.id_art AND m.id_suc = s.id_suc
     );
   ```
2. **Eliminar únicamente tras revisar el resultado anterior y confirmar el backup:**
   ```sql
   DELETE s FROM STOCK_SUCURSAL s
   WHERE s.cantidad_stock = 0
     AND NOT EXISTS (
       SELECT 1 FROM MOVIMIENTO m
       WHERE m.id_art = s.id_art AND m.id_suc = s.id_suc
     );
   ```
3. **Auditar umbrales contaminados en `0` (sin `UPDATE` masivo automático):**
   ```sql
   SELECT s.id_stock, p.codigo, p.nombre, suc.nombre AS sucursal, s.cantidad_stock, s.stock_min, p.stock_min_global
   FROM STOCK_SUCURSAL s
   JOIN PRODUCTO p ON p.id_art = s.id_art
   JOIN SUCURSAL suc ON suc.id_suc = s.id_suc
   WHERE s.cantidad_stock > 0
     AND s.stock_min = 0
     AND p.stock_min_global > 0;
   ```
   *(Cualquier ajuste sobre esos registros debe validarse manualmente para no pisar umbrales `0` configurados de forma intencional).*

---

## 5. Implementación y Notas

- Rama de implementación: `fix/inventario-stock-lazy-y-borrado-productos`
- Issue asociada: [#332](https://github.com/ISPC-WEB-2025/TodoStock/issues/332)
