
import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone as dt_tz
from urllib.parse import urljoin, urlparse

from django.conf import settings
from django.db import close_old_connections

log = logging.getLogger(__name__)


class ErrorRed(Exception):
    pass


def _http_json(url, datos, cabeceras=None):
    peticion = urllib.request.Request(
        url,
        data=json.dumps(datos).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "GameLoop/1.0",
            **(cabeceras or {})
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            cuerpo = r.read().decode("utf-8") or "{}"
    except urllib.error.HTTPError as e:
        raise ErrorRed(
            f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
        ) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ErrorRed(f"No se pudo conectar: {e}") from e

    try:
        return json.loads(cuerpo)
    except ValueError:
        return {}


def _recortar(texto, limite):
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"


class Red:
    clave = ""
    nombre = ""
    limite = 500

    def configurada(self):
        raise NotImplementedError

    def enviar(self, texto, imagen=""):
        raise NotImplementedError


class Telegram(Red):
    clave, nombre, limite = "telegram", "Telegram", 4000

    def configurada(self):
        return bool(
            settings.TELEGRAM_BOT_TOKEN
            and settings.TELEGRAM_CHAT_ID
        )

    def enviar(self, texto, imagen=""):
        if imagen:
            texto = f"{texto}\n{imagen}"

        r = _http_json(
            f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
            {
                "chat_id": settings.TELEGRAM_CHAT_ID,
                "text": _recortar(texto, self.limite)
            },
        )

        return f"mensaje {r.get('result', {}).get('message_id', '')}".strip()


class Discord(Red):
    clave, nombre, limite = "discord", "Discord", 2000

    def configurada(self):
        return bool(settings.DISCORD_WEBHOOK_URL)

    def enviar(self, texto, imagen=""):
        datos = {"content": _recortar(texto, self.limite)}

        if imagen:
            datos["embeds"] = [{"image": {"url": imagen}}]

        _http_json(settings.DISCORD_WEBHOOK_URL, datos)

        return "enviado al webhook"


class Instagram(Red):
    clave, nombre, limite = "instagram", "Instagram", 2200

    def configurada(self):
        return bool(
            getattr(settings, "INSTAGRAM_USER_ID", "")
            and getattr(settings, "META_ACCESS_TOKEN", "")
        )

    def enviar(self, texto, imagen=""):
        if not imagen:
            raise ErrorRed("Instagram necesita una imagen para publicar.")

        # Instagram necesita una URL pública de la imagen.
        imagen_url = urljoin(
            settings.PUBLIC_URL.rstrip("/") + "/",
            imagen
        )

        if urlparse(imagen_url).scheme not in ("http", "https"):
            raise ErrorRed("La imagen debe tener una URL pública.")

        version = getattr(settings, "META_GRAPH_VERSION", "v23.0")
        base = f"https://graph.facebook.com/{version}"
        cabeceras = {
            "Authorization": f"Bearer {settings.META_ACCESS_TOKEN}"
        }

        # 1. Crear el contenedor de la publicación.
        contenedor = _http_json(
            f"{base}/{settings.INSTAGRAM_USER_ID}/media",
            {
                "image_url": imagen_url,
                "caption": _recortar(texto, self.limite)
            },
            cabeceras
        )

        creation_id = contenedor.get("id")

        if not creation_id:
            raise ErrorRed("Instagram no ha creado el contenedor.")

        # 2. Publicar la imagen.
        resultado = _http_json(
            f"{base}/{settings.INSTAGRAM_USER_ID}/media_publish",
            {"creation_id": creation_id},
            cabeceras
        )

        return f"publicación {resultado.get('id', 'publicada')}"


class WhatsApp(Red):
    clave, nombre, limite = "whatsapp", "WhatsApp", 4096

    def configurada(self):
        return bool(
            getattr(settings, "META_ACCESS_TOKEN", "")
            and getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
            and getattr(settings, "WHATSAPP_DESTINO", "")
        )

    def enviar(self, texto, imagen=""):
        version = getattr(settings, "META_GRAPH_VERSION", "v23.0")

        url = (
            f"https://graph.facebook.com/{version}/"
            f"{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
        )

        r = _http_json(
            url,
            {
                "messaging_product": "whatsapp",
                "to": settings.WHATSAPP_DESTINO,
                "type": "text",
                "text": {
                    "body": _recortar(texto, self.limite)
                }
            },
            {
                "Authorization": f"Bearer {settings.META_ACCESS_TOKEN}"
            }
        )

        mensajes = r.get("messages", [])

        if not mensajes:
            raise ErrorRed("WhatsApp no ha confirmado el envío.")

        return f"mensaje {mensajes[0].get('id', 'enviado')}"


# Redes sociales disponibles.
REDES = {
    r.clave: r
    for r in (
        Telegram(),
        Discord(),
        Instagram(),
        WhatsApp()
    )
}


def modo_red(red):
    if settings.SOCIAL_DRY_RUN:
        return "simulado"

    return "real" if red.configurada() else "no_configurada"


def info_redes():
    return [
        {
            "clave": r.clave,
            "nombre": r.nombre,
            "modo": modo_red(r)
        }
        for r in REDES.values()
    ]


def texto_para(noticia):
    enlace = f"{settings.PUBLIC_URL}/#noticia-{noticia.id}"

    cabecera = f"🎮 {noticia.titulo}"

    if noticia.juego_id:
        cabecera += f" · {noticia.juego.nombre}"

    return f"{cabecera}\n\n{noticia.contenido}\n\n{enlace}"


def publicar_noticia(noticia_id):
    """Envía la noticia a cada red pendiente. Se ejecuta en un hilo aparte."""
    from .models import Noticia

    close_old_connections()

    try:
        noticia = Noticia.objects.select_related("juego").get(pk=noticia_id)
        texto = texto_para(noticia)

        for pub in noticia.publicaciones.filter(estado="pendiente"):
            red = REDES.get(pub.red)

            if red is None:
                pub.estado, pub.detalle = "error", "Red desconocida"

            elif settings.SOCIAL_DRY_RUN:
                log.info(
                    "[SIMULADO %s] %s",
                    red.nombre,
                    texto.replace("\n", " | ")
                )
                pub.estado = "simulada"
                pub.detalle = "Modo simulación activo (SOCIAL_DRY_RUN=1)"

            elif not red.configurada():
                pub.estado = "no_configurada"
                pub.detalle = "Faltan credenciales en el .env"

            else:
                try:
                    pub.detalle = red.enviar(texto, noticia.imagen)
                    pub.estado = "publicada"

                except ErrorRed as e:
                    log.warning("Fallo al publicar en %s: %s", red.nombre, e)
                    pub.estado, pub.detalle = "error", str(e)

                except Exception as e:  # noqa: BLE001
                    log.exception("Error inesperado en %s", red.nombre)
                    pub.estado = "error"
                    pub.detalle = f"Error inesperado: {e}"

            pub.save()

    finally:
        close_old_connections()


def lanzar_publicacion(noticia_id):
    threading.Thread(
        target=publicar_noticia,
        args=(noticia_id,),
        daemon=True
    ).start()
