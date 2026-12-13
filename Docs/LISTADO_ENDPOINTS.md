# 📋 Listado Completo de Endpoints — Backend TodoStock

Documento de referencia para el equipo de desarrollo (Frontend, Mobile y Backend). Describe de forma sencilla para qué sirve cada endpoint, qué método HTTP utiliza, quién tiene acceso y qué datos espera o devuelve.

---

## 📌 Convenciones y Base URLs

- **Base URL local (Web / Postman):** `http://localhost:8000/`
- **Base URL Emulador Android:** `http://10.0.2.2:8000/`
- **Base URL Dispositivo Físico:** `http://<TU_IP_LOCAL>:8000/` (ej. `http://192.168.1.50:8000/`)
- **Autenticación:** Los endpoints que requieren autenticación necesitan el encabezado:
  ```http
  Authorization: Bearer <access_token>
  ```

---

## 🔐 1. Módulo de Autenticación y Cuentas de Usuario (`/api/usuarios/`)

### 1.1 Acceso y Registro Público

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/usuarios/login/` | Público | **Iniciar sesión.** Envía email y contraseña. Retorna los tokens JWT (`access` y `refresh`), datos del usuario y sus roles (`es_admin`, `es_empleado`). Si la cuenta está inactiva responde `403` con `"motivo": "pendiente_aprobacion"` o `"cuenta_desactivada"`; si fue anonimizada responde `401`. |
| `POST` | `/api/usuarios/token/refresh/` | Público | **Renovar sesión.** Envía el token `refresh` y devuelve un nuevo `access_token` cuando el anterior vence, sin pedirle al usuario que vuelva a escribir su contraseña. |
| `POST` | `/api/usuarios/registro/` | Público | **Registrar nuevo usuario.** Envía nombre, email, DNI, fecha de nacimiento (`fdn` o `fecha_nacimiento`, no futura y entre 18 y 120 años) y contraseña. La cuenta se crea inactiva a la espera de que un Administrador la apruebe. |
| `POST` | `/api/usuarios/contacto/` | Público | **Formulario de contacto y soporte.** Envía asunto, mensaje y email. Guarda la consulta en los logs del servidor para asistencia técnica. |

---

### 1.2 Perfil Propio del Usuario Autenticado (`/me/`)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/usuarios/me/` | Autenticado | **Ver mi perfil.** Devuelve los datos del usuario conectado (nombre, email, DNI, rol asignado, estado). Ideal para cargar la info al abrir la app o refrescar pantalla. |
| `PATCH` | `/api/usuarios/me/` | Autenticado | **Editar mis datos.** Permite al usuario actualizar su propio nombre, DNI o fecha de nacimiento (no futura, rango 18–120 años). No permite cambiarse el rol ni el email por seguridad. |
| `DELETE` | `/api/usuarios/me/` | Autenticado | **Darse de baja definitiva.** Anonimiza datos personales (Opción A / `ADR-0011`: `eliminado_<id>@anonimo.local`, limpia DNI y fecha de nacimiento, inutiliza clave, revoca tokens y limpia PII/`ip_origen` en auditoría) registrando `BAJA_CUENTA`. Preserva FKs de movimientos y libera email/DNI. |
| `POST` | `/api/usuarios/me/change-password/` | Autenticado | **Cambiar mi contraseña.** Envía la contraseña actual y la nueva (mínimo 9 caracteres con letras, números y símbolos). |

---

### 1.4 Auditoría de Seguridad y Trazabilidad (Exclusivo Administradores)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/usuarios/auditoria/` | Admin | **Consultar logs de auditoría.** Devuelve el listado histórico de eventos de seguridad (bajas voluntarias/administrativas, altas, inicios de sesión exitosos y fallidos, cambios de rol y claves). Ordenado por fecha descendente. |
| `GET` | `/api/usuarios/auditoria/<id>/` | Admin | **Detalle de un evento de auditoría.** Información completa de un registro de auditoría individual (fecha, evento, correo, IP de origen y descripción). |

---


### 1.3 Administración de Usuarios y Roles (Exclusivo Administradores)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/usuarios/roles/` | Autenticado | **Listar roles del sistema.** Devuelve los roles existentes (`ADMINISTRADOR`, `EMPLEADO`). Muy útil para llenar desplegables/combos en formularios. |
| `GET` | `/api/usuarios/` | Admin | **Listar usuarios del padrón.** Excluye cuentas anonimizadas e incluye `anonimizado`, `fecha_baja` y `estado`. Admite filtros `?estado=` (singular/plural: `activo`, `pendiente`, `inactivo`, `todos`), `?is_active=true|false` y `?search=<texto>`. |
| `POST` | `/api/usuarios/` | Admin | **Crear un usuario nuevo directamente.** Permite al administrador crear un usuario ya activo y con rol asignado. Requiere `rol_id` válido si se crea activo (retorna `400` sin rol, salvo que se indique `is_active: false`) y `fecha_nacimiento` válida (no futura, 18–120 años). Rechaza `dni` nulo/vacío y `@anonimo.local`. |
| `GET` | `/api/usuarios/<id>/` | Admin | **Ver detalle de un usuario.** Información completa de un usuario específico según su ID (`404` si está anonimizado). |
| `PUT` / `PATCH` | `/api/usuarios/<id>/` | Admin | **Editar usuario / Aprobar cuenta.** Permite cambiar datos de un usuario (validando `fecha_nacimiento` entre 18 y 120 años) o **aprobarlo** enviando `{"is_active": true, "rol_id": 2}`. Activar sin rol o enviar `rol_id: null` sobre una cuenta activa retorna `400 Bad Request` (`rol_id` en `detalle`). Al desactivar (`is_active: false`) setea `fecha_baja` y audita `BAJA_USUARIO` (bloquea `is_superuser` y auto-desactivación). |
| `DELETE` | `/api/usuarios/<id>/` | Admin | **Rechazar, desactivar o eliminar definitivamente.** Sobre `pendiente` anonimiza (`BAJA_USUARIO`); sobre aprobado desactiva reversiblemente (`fecha_baja`); con `?definitivo=true` sobre cuenta inactiva anonimiza definitivamente respetando `ADR-0008`. |
| `POST` | `/api/usuarios/<id>/reset-password/` | Admin | **Restablecer contraseña de un usuario.** Permite a un administrador asignarle una nueva clave a un empleado que la haya olvidado. Rechaza con `400` si el usuario está en estado `pendiente`. |

---

## 📦 2. Módulo de Inventario y Catálogo (`/api/inventario/`)

### 2.1 Productos

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/productos/` | Autenticado | **Catálogo de productos.** Devuelve los productos. Permite buscar por texto (`?search=tornillo`), filtrar por código de barras/SKU (`?codigo=ALU-45`) o por categoría (`?id_cat=1`). |
| `POST` | `/api/inventario/productos/` | Admin | **Crear producto.** Da de alta un nuevo producto con su nombre, código, precio de venta, categoría y stock mínimo global. |
| `GET` | `/api/inventario/productos/<id>/` | Autenticado | **Detalle de un producto.** Información individual completa de un producto. |
| `PUT` / `PATCH` | `/api/inventario/productos/<id>/` | Admin | **Editar producto.** Modifica precio, descripción, nombre o categoría de un producto. |
| `DELETE` | `/api/inventario/productos/<id>/` | Admin | **Eliminar producto.** Borra físicamente el producto si no tiene stock > 0 ni movimientos históricos (limpiando filas residuales en `0` y enlaces de proveedor, y liberando el SKU). Si tiene stock activo o historial en `Movimiento`, devuelve `400` con mensaje diferenciado; `404` si no existe. |
| `GET` | `/api/inventario/productos/<id>/stock/` | Autenticado | **Ver stock del producto en todas las sedes.** Muestra cuánto stock físico hay de ese producto en cada sucursal. |

---

### 2.2 Categorías de Productos

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/categorias/` | Autenticado | **Listar categorías.** Muestra todas las categorías creadas (ej. Tornillería, Perfiles, Herramientas). Permite buscar por nombre con `?search=`. |
| `POST` | `/api/inventario/categorias/` | Admin | **Crear categoría.** Crea una nueva categoría. |
| `GET` | `/api/inventario/categorias/<id>/` | Autenticado | **Detalle de categoría.** Información de una categoría por su ID. |
| `PUT` / `PATCH` | `/api/inventario/categorias/<id>/` | Admin | **Editar categoría.** Modifica el nombre o descripción de la categoría. |
| `DELETE` | `/api/inventario/categorias/<id>/` | Admin | **Eliminar categoría.** Borra una categoría (valida que no tenga productos asociados). |
| `GET` | `/api/inventario/categorias/<id>/productos/` | Autenticado | **Productos de una categoría.** Devuelve todos los artículos que pertenecen a esa categoría específica. |

---

### 2.3 Sucursales

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/sucursales/` | Autenticado | **Listar sucursales.** Muestra las sedes físicas del negocio (nombre, dirección, si es Casa Central). |
| `POST` | `/api/inventario/sucursales/` | Admin | **Crear sucursal.** Agrega una nueva sucursal al sistema. |
| `GET` | `/api/inventario/sucursales/<id>/` | Autenticado | **Detalle de sucursal.** Datos de una sede puntual. |
| `PUT` / `PATCH` | `/api/inventario/sucursales/<id>/` | Admin | **Editar sucursal.** Modifica nombre, dirección o estado de la sucursal. |
| `DELETE` | `/api/inventario/sucursales/<id>/` | Admin | **Eliminar sucursal.** Borra la sede (valida que no sea Casa Central, que no tenga stock activo ni historial de movimientos). |
| `GET` | `/api/inventario/sucursales/<id>/inventario/` | Autenticado | **Inventario de la sucursal.** Lista los productos con registro de stock en esa sucursal (activos o agotados en `0` tras haber tenido movimiento), su cantidad actual y stock mínimo (`ADR-0012`). Permite filtrar con `?solo_con_stock=true` y `?search=`. |

---

### 2.4 Proveedores

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/proveedores/` | Admin | **Listar proveedores.** Muestra las empresas o personas que proveen mercadería (nombre, CUIT, email, teléfono, dirección). |
| `POST` | `/api/inventario/proveedores/` | Admin | **Crear proveedor.** Da de alta un nuevo proveedor. |
| `GET` | `/api/inventario/proveedores/<id>/` | Admin | **Detalle de proveedor.** Información puntual de un proveedor. |
| `PUT` / `PATCH` | `/api/inventario/proveedores/<id>/` | Admin | **Editar proveedor.** Actualiza información de contacto o fiscal de un proveedor. |
| `DELETE` | `/api/inventario/proveedores/<id>/` | Admin | **Eliminar proveedor.** Borra un proveedor. |

---

### 2.5 Asociación Producto - Proveedor

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/producto-proveedor/` | Admin | **Listar relaciones producto-proveedor.** Consulta qué proveedores abastecen qué artículos. |
| `POST` | `/api/inventario/producto-proveedor/` | Admin | **Vincular producto con proveedor.** Asocia un artículo con un proveedor. |
| `GET` | `/api/inventario/producto-proveedor/<id>/` | Admin | **Ver relación puntual.** Consulta el detalle de un vínculo. |
| `PUT` / `PATCH` | `/api/inventario/producto-proveedor/<id>/` | Admin | **Modificar relación.** Actualiza los datos del vínculo. |
| `DELETE` | `/api/inventario/producto-proveedor/<id>/` | Admin | **Eliminar relación.** Desvincula el producto del proveedor. |

---

### 2.6 Control Físico de Stock (`/stock/`)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/stock/` | Autenticado | **Tabla general de existencias.** Consulta el stock por producto y por sucursal. Admite filtros como `?id_art=1` o `?id_suc=2`. |
| `POST` | `/api/inventario/stock/` | Admin | **Inicializar stock.** Asigna existencias iniciales o stock mínimo a un producto en una sucursal específica. |
| `GET` | `/api/inventario/stock/<id>/` | Autenticado | **Ver registro de stock.** Detalle de una fila puntual de existencias. |
| `PUT` / `PATCH` | `/api/inventario/stock/<id>/` | Admin | **Ajustar stock directamente.** Modifica manualmente la cantidad o el stock mínimo de ese registro. |
| `DELETE` | `/api/inventario/stock/<id>/` | Admin | **Eliminar registro de stock.** Borra el registro de existencias físicas. |

---

### 2.7 Movimientos de Mercadería (`/movimientos/`)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/inventario/movimientos/` | Autenticado | **Historial y auditoría de movimientos.** Consulta todos los movimientos ocurridos. Permite filtrar por tipo (`?tipo=Salida`), por sucursal (`?id_suc=1`) o por producto (`?id_art=1`). |
| `POST` | `/api/inventario/movimientos/` | Autenticado / Admin | **Registrar un movimiento físico de stock.** Impacta directamente en las cantidades de stock de forma atómica y segura. |

#### Tipos de Movimientos posibles en el `POST`:
1. **`"Entrada"`** *(Solo Admin)*: Ingreso de mercadería comprada a un proveedor hacia la Casa Central. Incrementa el stock disponible.
   - Datos: `tipo`, `cantidad`, `id_art`, `id_suc`, `id_prov`, `motivo` (ej. remito o factura).
2. **`"Salida"`** *(Admin y Empleados)*: Descuenta mercadería por venta mostrador, merma o rotura. Valida automáticamente que haya suficiente stock disponible antes de restar.
   - Datos: `tipo`, `cantidad`, `id_art`, `id_suc`, `motivo` (ej. "Venta Ticket #104").
3. **`"Traslado"`** *(Admin y Empleados)*: Mueve mercadería de una sucursal a otra. Descuenta del origen y suma en el destino en un solo paso protegido.
   - Datos: `tipo`, `cantidad`, `id_art`, `id_suc` (origen), `id_suc_destino` (destino), `motivo`.

---

## 🛍️ 3. Módulo de Vendedor (`/api/vendedor/`)

| Método | Endpoint | Acceso | ¿Para qué sirve? |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/vendedor/` | Autenticado | **Índice del módulo vendedor.** Devuelve el enlace hacia el catálogo de venta. |
| `GET` | `/api/vendedor/productos/` | Autenticado | **Catálogo simplificado para venta.** Devuelve la lista de productos optimizada con precios e identificación para consultas rápidas de ventas en mostrador. |

---

## 💡 Resumen Rápido para Compartir

- **Para iniciar sesión o ver usuarios:** Todo cuelga de `/api/usuarios/` (`login/`, `registro/`, `me/`, `roles/`).
- **Para ver productos y categorías:** Cuelga de `/api/inventario/productos/` y `/api/inventario/categorias/`.
- **Para consultar stock de una tienda:** Usar `/api/inventario/sucursales/<id>/inventario/` (avisa si está bajo de stock).
- **Para vender, trasladar o ingresar stock:** Usar `POST /api/inventario/movimientos/` indicando `Salida`, `Traslado` o `Entrada`.
- **Para buscar un producto por código de barras / QR:** Usar `/api/inventario/productos/?codigo=<codigo>`.
