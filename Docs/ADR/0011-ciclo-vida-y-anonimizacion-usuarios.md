# 0011 - Ciclo de Vida y Anonimización de Usuarios

## Estado

Aceptado *(Extiende [ADR-0009](./0009-modelo-log-auditoria-desacoplado.md) sin modificarlo)*

## Contexto

En el modelo de autenticación y auditoría establecido hasta [ADR-0009](./0009-modelo-log-auditoria-desacoplado.md), tanto la baja voluntaria (`DELETE /api/usuarios/me/`) como la baja administrativa (`DELETE /api/usuarios/<id>/`) se resolvían marcando únicamente `is_active = False`. Esto generaba tres problemas concretos:

1. **Retención indefinida de PII tras la baja (`#305`):** al permanecer intactos `nombre`, `email`, `dni` y `fecha_nacimiento` en `usuarios_usuario` y el correo en `usuarios_log_auditoria`, la persona no podía ejercer la eliminación efectiva de sus datos personales ni volver a registrarse con el mismo `email` o `dni` (columnas `UNIQUE`).
2. **Ambigüedad en el login (`#313`):** al compartir `is_active = False`, `POST /api/usuarios/login/` respondía el mismo `403` (*"Cuenta pendiente de aprobación por el administrador."*) tanto para solicitudes nuevas sin aprobar como para cuentas desactivadas administrativamente o dadas de baja.
3. **Integridad referencial con `MOVIMIENTO`:** la tabla `MOVIMIENTO` referencia a `usuarios_usuario` con `on_delete=models.PROTECT`, por lo que eliminar físicamente la fila del usuario es inviable cuando existen operaciones históricas de stock.

## Decisión

Se formaliza el ciclo de vida completo de `Usuario` en cuatro estados derivados y un mecanismo de anonimización definitiva (**Opción A**):

### 1. Cuatro estados del usuario (`Usuario.estado`)
Se agregan en `Backend/usuarios/models.py` los campos `anonimizado` (`BooleanField(default=False, db_index=True)`) y `fecha_baja` (`DateTimeField(null=True, blank=True)`), y se hacen nullables `dni` y `fecha_nacimiento` (`null=True`, manteniendo `blank=False` por defecto). El invariante *"dni y fecha_nacimiento no nulos salvo en cuentas anonimizadas"* se garantiza explícitamente en la capa API (serializers con `allow_null=False` y `allow_blank=False`) y en Django Admin (`blank=False`), sin agregar un `CheckConstraint` en la base de datos. El estado se deriva únicamente desde `Usuario.estado`:
- `anonimizado`: `anonimizado=True`.
- `activo`: `is_active=True` (y `anonimizado=False`).
- `pendiente`: `not is_active and rol_id is None and fecha_baja is None`.
- `inactivo`: `not is_active` en el resto de los casos (baja administrativa reversible con datos y rol conservados).

### 2. Anonimización definitiva — Opción A (sin conservar email en texto plano)
La evidencia de la baja se preserva mediante el `usuario_id` interno (`eliminado_<id>@anonimo.local`) y su timestamp (`fecha_hora` en `LogAuditoria`, `fecha_baja` en `Usuario`), sin conservar el correo original en texto plano. Dentro de `with transaction.atomic():` (`anonimizar_usuario()`):
- **En `Usuario`:** se reemplazan `nombre = "Usuario eliminado"`, `email = f"eliminado_{usuario.pk}@anonimo.local"`, `dni = None`, `fecha_nacimiento = None`, `rol = None`, `is_active = False`, `is_staff = False`, `anonimizado = True`, `fecha_baja = timezone.now()`, y se ejecuta `set_unusable_password()`.
- **Revocación de sesiones/tokens:** se eliminan tokens DRF (`Token.objects.filter(user=usuario).delete()`) y los tokens JWT existentes quedan rechazados automáticamente por `is_active=False`.
- **En `LogAuditoria`:**
  - *Logs propios* (`usuario=usuario` o `usuario_email__iexact=email_original`): se reemplaza `usuario_email` por `email_anonimo`, se sanitiza toda ocurrencia case-insensitive de `email_original` en `descripcion`, y **se nulifica `ip_origen=None` por minimización** *(se pierde la capacidad de investigar a posteriori desde qué IP actuó esa cuenta; se acepta por tratarse de un sistema interno sin obligación legal de retención de IPs)*.
  - *Logs de terceros* que mencionen `email_original` en `descripcion`: se sanitiza únicamente `descripcion`, preservando intactos el `usuario_email` y `ip_origen` del tercero.
  - Se registra el evento de cierre (`BAJA_CUENTA` o `BAJA_USUARIO`) con `email_anonimo` y sin `ip_origen` (`request=None, ip=None`).
- **Preservación de `MOVIMIENTO`:** la fila técnica de `Usuario` permanece en BD para no violar `on_delete=models.PROTECT` en `MOVIMIENTO.id_usuario`, ocultándose del padrón (`anonimizado=False` en `UserViewSet.get_queryset()`).
- **Dominio reservado:** se rechaza con `400` cualquier alta, registro o edición con correos terminados en `@anonimo.local` (case-insensitive).

### 3. Matriz de operaciones y diferenciación en Login (`#313`)
- **Pendiente:** aprobar con `PATCH /api/usuarios/<id>/` (`{is_active: true, rol_id}`) → `activo`; rechazar con `DELETE /api/usuarios/<id>/` → anonimiza (`BAJA_USUARIO`) y libera email/DNI. `reset-password` rechazado con `400`.
- **Activo:** desactivar reversiblemente con `PATCH {"is_active": false}` o `DELETE` (sin `?definitivo=true`) → setea `fecha_baja`, conserva datos/rol y audita `BAJA_USUARIO` (blindado por `ADR-0008` contra superuser y auto-desactivación desde panel admin).
- **Inactivo:** reactivar con `PATCH {"is_active": true}` (limpia `fecha_baja`); eliminar definitivamente con `DELETE /api/usuarios/<id>/?definitivo=true` (exige `is_active=False` previo y blindaje `ADR-0008`).
- **Login (`POST /api/usuarios/login/`):** gracias a `AllowAllUsersModelBackend`, `authenticate()` valida credenciales aun con `is_active=False`, permitiendo distinguir:
  - `pendiente` → `403` con `"motivo": "pendiente_aprobacion"`.
  - `inactivo` → `403` con `"motivo": "cuenta_desactivada"`.
  - `anonimizado` (password inutilizable o email liberado) → `401`.

## Consecuencias

### Positivas (+)
- Cumplimiento real del derecho de supresión/baja voluntaria (`#305`) sin romper integridad referencial de `MOVIMIENTO` ni perder trazabilidad estructural.
- Liberación inmediata de `email` y `dni` para re-registro legítimo con un nuevo `id`.
- Mensajes de rechazo claros y accionables en `POST /api/usuarios/login/` (`#313`) mediante el campo `"motivo"`.
- Filtrado limpio del padrón en servidor (`?estado=`, `?is_active=`, `?search=`) sin exponer registros anonimizados.

### Negativas / Trade-offs (-)
- Al nulificar `ip_origen` y reemplazar el email en `LogAuditoria`, no es posible auditar retroactivamente desde qué IP o correo real operó una cuenta ya anonimizada.
- Requiere migración `0003` en `usuarios` (`dni` y `fecha_nacimiento` nullables + `anonimizado` + `fecha_baja`).

## Fuera de alcance

- Políticas de retención, archivado o rotación periódica de registros antiguos de `LogAuditoria`.
- Purga o reescritura de backups históricos de la base de datos generados con anterioridad a la baja definitiva.

## Implementación / Notas

- Rama: `feature/anonimizacion-ciclo-vida-usuarios`
- Issues asociados: `#305`, `#313`
- Extiende: [ADR-0009](./0009-modelo-log-auditoria-desacoplado.md), [ADR-0008](./0008-blindaje-jerarquia-admin-y-autoservicio-perfil.md)
