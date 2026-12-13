"""API JSON de GameLoop. Autenticación por token firmado (cabecera Authorization: Bearer)."""
import json
import re
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import redes
from .models import (Amistad, Comentario, Grupo, Juego, Noticia, Pertenencia,
                     Publicacion, Reaccion, Usuario, amigos_de)

SALT = "gameloop.auth"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MAX_INTENTOS = 8
VENTANA_INTENTOS = 300
PAGINA = 15


# ---------------------------------------------------------------- utilidades

class ApiError(Exception):
    def __init__(self, mensaje, status=400, campos=None):
        super().__init__(mensaje)
        self.mensaje, self.status, self.campos = mensaje, status, campos or {}


def crear_token(usuario):
    return signing.dumps({"uid": usuario.id, "v": usuario.password[-10:]}, salt=SALT)


def usuario_desde_token(request):
    cabecera = request.headers.get("Authorization", "")
    if not cabecera.startswith("Bearer "):
        raise ApiError("Necesitas iniciar sesión", 401)
    try:
        datos = signing.loads(cabecera[7:], salt=SALT, max_age=settings.TOKEN_DIAS * 86400)
        usuario = Usuario.objects.get(pk=datos["uid"], is_active=True)
    except (signing.BadSignature, Usuario.DoesNotExist, KeyError):
        raise ApiError("La sesión ha caducado, vuelve a entrar", 401)
    if usuario.password[-10:] != datos.get("v"):
        raise ApiError("La sesión ha caducado, vuelve a entrar", 401)
    return usuario


def marcar_actividad(usuario):
    ahora = timezone.now()
    if not usuario.ultima_actividad or ahora - usuario.ultima_actividad > timedelta(seconds=30):
        Usuario.objects.filter(pk=usuario.pk).update(ultima_actividad=ahora)
        usuario.ultima_actividad = ahora


def api(metodos, auth=True):
    def decorador(fn):
        @csrf_exempt
        @wraps(fn)
        def envoltorio(request, *args, **kwargs):
            if request.method not in metodos:
                return JsonResponse({"error": "Método no permitido"}, status=405)
            try:
                if auth:
                    request.user = usuario_desde_token(request)
                    marcar_actividad(request.user)
                return fn(request, *args, **kwargs)
            except ApiError as e:
                return JsonResponse({"error": e.mensaje, "campos": e.campos}, status=e.status)
        return envoltorio
    return decorador


def datos(request):
    try:
        cuerpo = json.loads(request.body or b"{}")
    except ValueError:
        raise ApiError("JSON no válido")
    if not isinstance(cuerpo, dict):
        raise ApiError("Se esperaba un objeto JSON")
    return cuerpo


def texto(d, campo, maximo, obligatorio=True, errores=None, nombre=None):
    valor = d.get(campo)
    valor = valor.strip() if isinstance(valor, str) else ""
    if errores is not None:
        if obligatorio and not valor:
            errores[campo] = f"{nombre or campo} es obligatorio"
        elif len(valor) > maximo:
            errores[campo] = f"{nombre or campo} no puede superar {maximo} caracteres"
    return valor


def url_http(valor):
    if not valor:
        return ""
    try:
        URLValidator(schemes=["http", "https"])(valor)
    except ValidationError:
        raise ApiError("La URL de la imagen no es válida", 400, {"imagen": "Debe ser una URL http(s)"})
    return valor


# ------------------------------------------------------------ serializadores

def usuario_json(u):
    return {"id": u.id, "username": u.username, "foto": u.foto_perfil, "biografia": u.biografia}


def amigo_json(u):
    return {**usuario_json(u), "en_linea": u.en_linea,
            "visto": u.ultima_actividad.isoformat() if u.ultima_actividad else None}


def publicacion_json(p):
    return {"red": p.red, "estado": p.estado, "detalle": p.detalle}


def noticia_json(n, yo, reacciones=None):
    mias = {r.noticia_id: r.tipo for r in reacciones} if reacciones is not None else {}
    return {
        "id": n.id,
        "titulo": n.titulo,
        "contenido": n.contenido,
        "imagen": n.imagen,
        "fecha": n.fecha_publicacion.isoformat(),
        "autor": usuario_json(n.autor),
        "grupo": {"id": n.grupo_id, "nombre": n.grupo.nombre} if n.grupo_id else None,
        "juego": {"id": n.juego_id, "nombre": n.juego.nombre} if n.juego_id else None,
        "me_gusta": getattr(n, "n_me_gusta", 0),
        "no_me_gusta": getattr(n, "n_no_me_gusta", 0),
        "comentarios": getattr(n, "n_comentarios", 0),
        "mi_reaccion": mias.get(n.id),
        "es_mia": n.autor_id == yo.id,
        "publicaciones": [publicacion_json(p) for p in n.publicaciones.all()],
    }


def noticias_qs():
    return (Noticia.objects.select_related("autor", "grupo", "juego").prefetch_related("publicaciones")
            .annotate(n_me_gusta=Count("reacciones", filter=Q(reacciones__tipo="me_gusta"), distinct=True),
                      n_no_me_gusta=Count("reacciones", filter=Q(reacciones__tipo="no_me_gusta"), distinct=True),
                      n_comentarios=Count("comentarios", distinct=True)))


# ----------------------------------------------------------------- autenticación

@api(["GET"], auth=False)
def salud(request):
    return JsonResponse({"ok": True})


@api(["POST"], auth=False)
def registro(request):
    d = datos(request)
    errores = {}
    username = texto(d, "username", 30, errores=errores, nombre="El usuario")
    email = texto(d, "email", 254, errores=errores, nombre="El correo").lower()
    password = d.get("password") if isinstance(d.get("password"), str) else ""
    password2 = d.get("password2", password)

    if username and "username" not in errores and not USERNAME_RE.match(username):
        errores["username"] = "Entre 3 y 30 caracteres: letras, números, punto, guion y guion bajo"
    if email and "email" not in errores:
        try:
            validate_email(email)
        except ValidationError:
            errores["email"] = "Correo electrónico no válido"
    if not password:
        errores["password"] = "La contraseña es obligatoria"
    elif password != password2:
        errores["password2"] = "Las contraseñas no coinciden"
    if "username" not in errores and Usuario.objects.filter(username__iexact=username).exists():
        errores["username"] = "Ese nombre de usuario ya está en uso"
    if "email" not in errores and Usuario.objects.filter(email__iexact=email).exists():
        errores["email"] = "Ya existe una cuenta con ese correo"
    if password and "password" not in errores and not errores:
        try:
            validate_password(password, Usuario(username=username, email=email))
        except ValidationError as e:
            errores["password"] = " ".join(e.messages)
    if errores:
        raise ApiError("Revisa los datos del formulario", 400, errores)

    try:
        usuario = Usuario.objects.create_user(username=username, email=email, password=password,
                                              ultima_actividad=timezone.now())
    except IntegrityError:
        raise ApiError("Ese usuario o correo ya existe", 400)
    return JsonResponse({"token": crear_token(usuario), "usuario": usuario_json(usuario)}, status=201)


def _ip(request):
    return request.headers.get("X-Real-IP") or request.META.get("REMOTE_ADDR", "?")


@api(["POST"], auth=False)
def login(request):
    d = datos(request)
    ident = str(d.get("usuario", "")).strip()
    password = d.get("password") if isinstance(d.get("password"), str) else ""
    if not ident or not password:
        raise ApiError("Introduce usuario y contraseña", 400)

    clave = f"intentos:{_ip(request)}:{ident.lower()}"
    if cache.get(clave, 0) >= MAX_INTENTOS:
        raise ApiError("Demasiados intentos. Espera unos minutos.", 429)

    usuario = Usuario.objects.filter(Q(username__iexact=ident) | Q(email__iexact=ident)).first()
    if not usuario or not usuario.is_active or not usuario.check_password(password):
        cache.set(clave, cache.get(clave, 0) + 1, VENTANA_INTENTOS)
        raise ApiError("Usuario o contraseña incorrectos", 401)

    cache.delete(clave)
    marcar_actividad(usuario)
    return JsonResponse({"token": crear_token(usuario), "usuario": usuario_json(usuario)})


@api(["GET"])
def yo(request):
    return JsonResponse({"usuario": usuario_json(request.user)})


# ------------------------------------------------------------- grupos y temas

def grupo_json(g, mis_ids):
    return {"id": g.id, "nombre": g.nombre, "descripcion": g.descripcion,
            "miembros": getattr(g, "n_miembros", 0), "unido": g.id in mis_ids,
            "juego": g.juego.nombre if g.juego_id else None}


@api(["GET", "POST"])
def grupos(request):
    if request.method == "POST":
        d = datos(request)
        errores = {}
        nombre = texto(d, "nombre", 100, errores=errores, nombre="El nombre")
        descripcion = texto(d, "descripcion", 500, obligatorio=False, errores=errores, nombre="La descripción")
        if not errores and Grupo.objects.filter(nombre__iexact=nombre).exists():
            errores["nombre"] = "Ya existe un grupo con ese nombre"
        if errores:
            raise ApiError("Revisa los datos", 400, errores)
        with transaction.atomic():
            g = Grupo.objects.create(nombre=nombre, descripcion=descripcion)
            Pertenencia.objects.create(usuario=request.user, grupo=g, rol="admin")
        g.n_miembros = 1
        return JsonResponse(grupo_json(g, {g.id}), status=201)

    mis = set(Pertenencia.objects.filter(usuario=request.user).values_list("grupo_id", flat=True))
    lista = Grupo.objects.select_related("juego").annotate(n_miembros=Count("pertenencia"))
    return JsonResponse({"grupos": [grupo_json(g, mis) for g in lista]})


@api(["POST"])
def grupo_unirse(request, grupo_id):
    grupo = Grupo.objects.filter(pk=grupo_id).first()
    if not grupo:
        raise ApiError("El grupo no existe", 404)
    Pertenencia.objects.get_or_create(usuario=request.user, grupo=grupo)
    return JsonResponse({"ok": True})


@api(["POST"])
def grupo_salir(request, grupo_id):
    Pertenencia.objects.filter(usuario=request.user, grupo_id=grupo_id).delete()
    return JsonResponse({"ok": True})


@api(["GET"])
def temas(request):
    lista = Juego.objects.annotate(n=Count("noticias"))
    return JsonResponse({"temas": [{"id": j.id, "nombre": j.nombre, "genero": j.genero, "noticias": j.n} for j in lista]})


# -------------------------------------------------------------------- noticias

@api(["GET"])
def redes_disponibles(request):
    return JsonResponse({"redes": redes.info_redes()})


@api(["GET", "POST"])
def noticias(request):
    if request.method == "POST":
        return _crear_noticia(request)

    qs = noticias_qs()
    g, j = request.GET.get("grupo"), request.GET.get("juego")
    if g and g.isdigit():
        qs = qs.filter(grupo_id=int(g))
    if j and j.isdigit():
        qs = qs.filter(juego_id=int(j))
    if request.GET.get("scope") == "mis_grupos":
        qs = qs.filter(grupo__pertenencia__usuario=request.user)
    antes = request.GET.get("antes")
    if antes and antes.isdigit():
        qs = qs.filter(id__lt=int(antes))
    pagina = list(qs.order_by("-id")[: PAGINA + 1])
    hay_mas = len(pagina) > PAGINA
    pagina = pagina[:PAGINA]
    mias = list(Reaccion.objects.filter(usuario=request.user, noticia__in=pagina))
    return JsonResponse({"noticias": [noticia_json(n, request.user, mias) for n in pagina], "hay_mas": hay_mas})


def _crear_noticia(request):
    d = datos(request)
    errores = {}
    titulo = texto(d, "titulo", 200, errores=errores, nombre="El título")
    contenido = texto(d, "contenido", 3000, errores=errores, nombre="El contenido")
    imagen = url_http(texto(d, "imagen", 500, obligatorio=False, errores=errores, nombre="La imagen"))

    grupo = juego = None
    if d.get("grupo"):
        grupo = Grupo.objects.filter(pk=d["grupo"]).first() if str(d["grupo"]).isdigit() else None
        if not grupo:
            errores["grupo"] = "El grupo no existe"
        elif not Pertenencia.objects.filter(usuario=request.user, grupo=grupo).exists():
            errores["grupo"] = "Debes ser miembro del grupo para publicar en él"
    if d.get("juego"):
        juego = Juego.objects.filter(pk=d["juego"]).first() if str(d["juego"]).isdigit() else None
        if not juego:
            errores["juego"] = "El tema no existe"

    elegidas = d.get("redes") or []
    if not isinstance(elegidas, list) or any(r not in redes.REDES for r in elegidas):
        errores["redes"] = "Red social no válida"
    if errores:
        raise ApiError("Revisa los datos de la noticia", 400, errores)

    with transaction.atomic():
        n = Noticia.objects.create(titulo=titulo, contenido=contenido, imagen=imagen,
                                   autor=request.user, grupo=grupo, juego=juego)
        for clave in dict.fromkeys(elegidas):
            Publicacion.objects.create(noticia=n, red=clave)
        if elegidas:
            transaction.on_commit(lambda: redes.lanzar_publicacion(n.id))

    n = noticias_qs().get(pk=n.pk)
    return JsonResponse(noticia_json(n, request.user, []), status=201)


@api(["DELETE", "GET"])
def noticia_detalle(request, noticia_id):
    n = noticias_qs().filter(pk=noticia_id).first()
    if not n:
        raise ApiError("La noticia no existe", 404)
    if request.method == "DELETE":
        if n.autor_id != request.user.id:
            raise ApiError("Solo el autor puede borrar la noticia", 403)
        n.delete()
        return JsonResponse({"ok": True})
    mias = list(Reaccion.objects.filter(usuario=request.user, noticia=n))
    return JsonResponse(noticia_json(n, request.user, mias))


@api(["GET"])
def noticia_publicaciones(request, noticia_id):
    if not Noticia.objects.filter(pk=noticia_id).exists():
        raise ApiError("La noticia no existe", 404)
    pubs = Publicacion.objects.filter(noticia_id=noticia_id)
    return JsonResponse({"publicaciones": [publicacion_json(p) for p in pubs]})


@api(["POST"])
def noticia_reaccion(request, noticia_id):
    if not Noticia.objects.filter(pk=noticia_id).exists():
        raise ApiError("La noticia no existe", 404)
    tipo = datos(request).get("tipo")
    if tipo not in ("me_gusta", "no_me_gusta"):
        raise ApiError("Tipo de reacción no válido")
    actual = Reaccion.objects.filter(usuario=request.user, noticia_id=noticia_id).first()
    if actual and actual.tipo == tipo:
        actual.delete()
    else:
        Reaccion.objects.update_or_create(usuario=request.user, noticia_id=noticia_id, defaults={"tipo": tipo})
    n = noticias_qs().get(pk=noticia_id)
    mias = list(Reaccion.objects.filter(usuario=request.user, noticia=n))
    return JsonResponse(noticia_json(n, request.user, mias))


@api(["GET", "POST"])
def noticia_comentarios(request, noticia_id):
    if not Noticia.objects.filter(pk=noticia_id).exists():
        raise ApiError("La noticia no existe", 404)
    if request.method == "POST":
        errores = {}
        contenido = texto(datos(request), "contenido", 1000, errores=errores, nombre="El comentario")
        if errores:
            raise ApiError(errores["contenido"], 400, errores)
        Comentario.objects.create(contenido=contenido, usuario=request.user, noticia_id=noticia_id)
    lista = Comentario.objects.filter(noticia_id=noticia_id).select_related("usuario")
    return JsonResponse({"comentarios": [
        {"id": c.id, "contenido": c.contenido, "fecha": c.fecha.isoformat(), "usuario": usuario_json(c.usuario)}
        for c in lista]})


# --------------------------------------------------------------------- amigos

def _relacion(yo_, otro_id):
    a = Amistad.objects.filter(Q(usuario_origen=yo_, usuario_destino_id=otro_id) |
                               Q(usuario_origen_id=otro_id, usuario_destino=yo_)).first()
    if not a:
        return "ninguna"
    if a.estado == "aceptada":
        return "amigo"
    return "enviada" if a.usuario_origen_id == yo_.id else "recibida"


@api(["GET"])
def amigos(request):
    lista = sorted(amigos_de(request.user), key=lambda u: (not u.en_linea, u.username.lower()))
    recibidas = Amistad.objects.filter(usuario_destino=request.user, estado="pendiente").select_related("usuario_origen")
    return JsonResponse({
        "amigos": [amigo_json(u) for u in lista],
        "solicitudes": [{"id": a.id, "usuario": usuario_json(a.usuario_origen)} for a in recibidas],
    })


@api(["GET"])
def usuarios_buscar(request):
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"usuarios": []})
    encontrados = Usuario.objects.filter(username__icontains=q, is_active=True).exclude(pk=request.user.pk)[:8]
    return JsonResponse({"usuarios": [{**usuario_json(u), "relacion": _relacion(request.user, u.id)} for u in encontrados]})


@api(["POST"])
def amistad_solicitar(request):
    otro = Usuario.objects.filter(pk=datos(request).get("usuario_id") or 0, is_active=True).first()
    if not otro or otro.pk == request.user.pk:
        raise ApiError("Usuario no válido")
    inversa = Amistad.objects.filter(usuario_origen=otro, usuario_destino=request.user).first()
    if inversa:  # ya te la había enviado: se acepta directamente
        if inversa.estado == "pendiente":
            inversa.estado, inversa.fecha_aceptacion = "aceptada", timezone.now()
            inversa.save()
        return JsonResponse({"relacion": "amigo"})
    Amistad.objects.get_or_create(usuario_origen=request.user, usuario_destino=otro)
    return JsonResponse({"relacion": _relacion(request.user, otro.id)}, status=201)


@api(["POST"])
def amistad_responder(request, amistad_id):
    a = Amistad.objects.filter(pk=amistad_id, usuario_destino=request.user, estado="pendiente").first()
    if not a:
        raise ApiError("Solicitud no encontrada", 404)
    accion = datos(request).get("accion")
    if accion == "aceptar":
        a.estado, a.fecha_aceptacion = "aceptada", timezone.now()
        a.save()
    elif accion == "rechazar":
        a.delete()
    else:
        raise ApiError("Acción no válida")
    return JsonResponse({"ok": True})


@api(["POST"])
def amistad_eliminar(request, usuario_id):
    Amistad.objects.filter(Q(usuario_origen=request.user, usuario_destino_id=usuario_id) |
                           Q(usuario_origen_id=usuario_id, usuario_destino=request.user)).delete()
    return JsonResponse({"ok": True})
