
"""Endpoints para consultar y modificar el perfil de GameLoop."""

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError
from django.http import JsonResponse

from . import views as v
from .models import Usuario


@v.api(["GET", "PUT"])
def perfil(request):
    """Consultar o modificar el perfil del usuario autenticado."""

    if request.method == "GET":
        return JsonResponse({
            "perfil": {
                "id": request.user.id,
                "username": request.user.username,
                "email": request.user.email,
                "foto": request.user.foto_perfil,
                "biografia": request.user.biografia,
            }
        })

    d = v.datos(request)
    errores = {}

    username = v.texto(d, "username", 30, errores=errores, nombre="El usuario")
    email = v.texto(d, "email", 254, errores=errores, nombre="El correo").lower()
    biografia = v.texto(
        d, "biografia", 500, obligatorio=False,
        errores=errores, nombre="La biografía"
    )
    foto = v.texto(
        d, "foto", 2000, obligatorio=False,
        errores=errores, nombre="El avatar"
    )

    if username and not v.USERNAME_RE.match(username):
        errores["username"] = (
            "Entre 3 y 30 caracteres: letras, números, punto, "
            "guion y guion bajo"
        )

    if email:
        try:
            v.validate_email(email)
        except ValidationError:
            errores["email"] = "El correo electrónico no es válido"

    if foto:
        try:
            URLValidator(schemes=["http", "https"])(foto)
        except ValidationError:
            errores["foto"] = "Introduce una URL de imagen válida"

    if Usuario.objects.filter(
        username__iexact=username
    ).exclude(pk=request.user.pk).exists():
        errores["username"] = "Ese nombre de usuario ya está ocupado"

    if Usuario.objects.filter(
        email__iexact=email
    ).exclude(pk=request.user.pk).exists():
        errores["email"] = "Ese correo ya está registrado"

    if errores:
        raise v.ApiError("Revisa los datos del perfil", 400, errores)

    usuario = request.user
    usuario.username = username
    usuario.email = email
    usuario.biografia = biografia
    usuario.foto_perfil = foto

    try:
        usuario.save(update_fields=[
            "username", "email", "biografia", "foto_perfil"
        ])
    except IntegrityError:
        raise v.ApiError("El usuario o correo ya está registrado")

    return JsonResponse({
        "ok": True,
        "perfil": {
            "id": usuario.id,
            "username": usuario.username,
            "email": usuario.email,
            "foto": usuario.foto_perfil,
            "biografia": usuario.biografia,
        }
    })


@v.api(["POST"])
def cambiar_password(request):
    """Cambiar la contraseña verificando primero la actual."""

    d = v.datos(request)

    actual = d.get("password_actual", "")
    nueva = d.get("password_nueva", "")
    confirmacion = d.get("password_confirmacion", "")

    errores = {}

    if not isinstance(actual, str) or not actual:
        errores["password_actual"] = "Introduce tu contraseña actual"
    elif not request.user.check_password(actual):
        errores["password_actual"] = "La contraseña actual es incorrecta"

    if not isinstance(nueva, str) or not nueva:
        errores["password_nueva"] = "Introduce la nueva contraseña"
    elif not isinstance(confirmacion, str) or nueva != confirmacion:
        errores["password_confirmacion"] = "Las contraseñas no coinciden"

    if nueva and not errores:
        try:
            validate_password(nueva, request.user)
        except ValidationError as e:
            errores["password_nueva"] = " ".join(e.messages)

    if errores:
        raise v.ApiError(
            "Revisa los datos de la contraseña", 400, errores
        )

    request.user.set_password(nueva)
    request.user.save(update_fields=["password"])

    return JsonResponse({
        "ok": True,
        "mensaje": "Contraseña actualizada",
        "token": v.crear_token(request.user),
    })
