import logging
import re
from typing import Optional
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.authtoken.models import Token
from .models import LogAuditoria, Usuario

logger = logging.getLogger(__name__)


def obtener_ip_cliente(request: Optional[HttpRequest]) -> Optional[str]:
    """
    Obtiene la dirección IP del cliente a partir de los encabezados HTTP.
    Soporta proxies y balanceadores (HTTP_X_FORWARDED_FOR).
    """
    if not request:
        return None
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        ip = x_forwarded_for.split(",")[0].strip()
    else:
        ip = request.META.get("REMOTE_ADDR")
    return ip


def registrar_auditoria(
    evento: str,
    usuario: Optional[Usuario] = None,
    email: Optional[str] = None,
    descripcion: str = "",
    request: Optional[HttpRequest] = None,
    ip: Optional[str] = None,
) -> Optional[LogAuditoria]:
    """
    Registra un evento de seguridad en la tabla LogAuditoria y en los logs del servidor.
    Diseñado para ser seguro y tolerante a fallos:
    - Desacoplado: Preserva el email aun si el usuario es None, inactivo o anónimo.
    - No bloqueante: Ante cualquier fallo al guardar, registra el error y retorna None
      sin interrumpir el flujo transaccional principal.
    """
    try:
        usuario_email = email
        user_obj = usuario

        if not usuario_email and user_obj and hasattr(user_obj, "email"):
            usuario_email = user_obj.email

        if not usuario_email and request and hasattr(request, "user") and request.user.is_authenticated:
            usuario_email = getattr(request.user, "email", "")
            if not user_obj:
                user_obj = request.user

        if not usuario_email:
            usuario_email = "anonimo@sistema.local"

        ip_origen = ip
        if not ip_origen and request:
            ip_origen = obtener_ip_cliente(request)

        # Solo asociamos ForeignKey si es un Usuario persistido en BD
        user_fk = user_obj if (user_obj and hasattr(user_obj, "pk") and user_obj.pk) else None

        log_entry = LogAuditoria.objects.create(
            usuario=user_fk,
            usuario_email=usuario_email,
            evento=evento,
            descripcion=descripcion,
            ip_origen=ip_origen,
        )

        logger.info(
            "[AUDITORIA] %s | Usuario: %s | IP: %s | Detalle: %s",
            evento,
            usuario_email,
            ip_origen or "N/A",
            descripcion,
        )
        return log_entry
    except Exception as e:
        logger.exception("[AUDITORIA ERROR] Fallo al asentar log de auditoría: %s", str(e))
        return None


def anonimizar_usuario(
    usuario: Usuario,
    request: Optional[HttpRequest] = None,
    evento: str = "BAJA_CUENTA",
    descripcion: Optional[str] = None,
) -> str:
    """
    Anonimiza definitivamente los datos personales de un usuario siguiendo Opción A (ADR-0011):
    - Reemplaza PII en Usuario (email -> eliminado_<id>@anonimo.local, dni=None, fecha_nacimiento=None).
    - Inutiliza contraseña y revoca tokens DRF (JWT queda rechazado por is_active=False).
    - En LogAuditoria propio: anonimiza usuario_email, nulifica ip_origen y sanitiza descripcion.
    - En LogAuditoria de terceros: sanitiza únicamente menciones de email_original en descripcion.
    - Asienta el evento de cierre con email_anonimo y sin ip_origen.
    """
    with transaction.atomic():
        email_original = usuario.email
        email_anonimo = f"eliminado_{usuario.pk}@anonimo.local"

        usuario.nombre = "Usuario eliminado"
        usuario.email = email_anonimo
        usuario.dni = None
        usuario.fecha_nacimiento = None
        usuario.rol = None
        usuario.is_active = False
        usuario.is_staff = False
        usuario.anonimizado = True
        usuario.fecha_baja = timezone.now()
        usuario.set_unusable_password()
        usuario.save()

        Token.objects.filter(user=usuario).delete()

        patron_email = re.compile(re.escape(email_original), flags=re.IGNORECASE)

        logs_propios = list(
            LogAuditoria.objects.filter(
                Q(usuario=usuario) | Q(usuario_email__iexact=email_original)
            )
        )
        pks_propios = [log.pk for log in logs_propios]
        for log in logs_propios:
            log.usuario_email = email_anonimo
            log.ip_origen = None
            if log.descripcion:
                log.descripcion = patron_email.sub(email_anonimo, log.descripcion)
            log.save(update_fields=["usuario_email", "ip_origen", "descripcion"])

        logs_terceros = LogAuditoria.objects.filter(
            descripcion__icontains=email_original
        ).exclude(pk__in=pks_propios)
        for log in logs_terceros:
            if log.descripcion:
                log.descripcion = patron_email.sub(email_anonimo, log.descripcion)
                log.save(update_fields=["descripcion"])

        desc_cierre = (
            descripcion
            or f"Baja voluntaria y anonimización definitiva de cuenta ({email_anonimo})."
        )
        desc_cierre = patron_email.sub(email_anonimo, desc_cierre)

        registrar_auditoria(
            evento=evento,
            usuario=usuario,
            email=email_anonimo,
            descripcion=desc_cierre,
            request=None,
            ip=None,
        )

        return email_anonimo
