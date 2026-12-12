"""Publicación de noticias en redes sociales externas.

Cada red es una clase con `configurada()` y `enviar()`. Para añadir otra
(X, LinkedIn…) basta con crear una clase nueva y registrarla en REDES.
Solo se usa la librería estándar (urllib), sin dependencias extra.
"""
import json
import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone as dt_tz

from django.conf import settings
from django.db import close_old_connections

log = logging.getLogger(__name__)


class ErrorRed(Exception):
    pass


def _http_json(url, datos, cabeceras=None):
    peticion = urllib.request.Request(
        url,
        data=json.dumps(datos).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "GameLoop/1.0", **(cabeceras or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(peticion, timeout=10) as r:
            cuerpo = r.read().decode("utf-8") or "{}"
    except urllib.error.HTTPError as e:
        raise ErrorRed(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ErrorRed(f"No se pudo conectar: {e}") from e
    try:
        return json.loads(cuerpo)
    except ValueError:
        return {}


def _recortar(texto, limite):
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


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
        return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID)

    def enviar(self, texto, imagen=""):
        if imagen:
            texto = f"{texto}\n{imagen}"
        r = _http_json(
            f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
            {"chat_id": settings.TELEGRAM_CHAT_ID, "text": _recortar(texto, self.limite)},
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


class Mastodon(Red):
    clave, nombre, limite = "mastodon", "Mastodon", 500

    def configurada(self):
        return bool(settings.MASTODON_URL and settings.MASTODON_TOKEN)

    def enviar(self, texto, imagen=""):
        r = _http_json(
            f"{settings.MASTODON_URL}/api/v1/statuses",
            {"status": _recortar(texto, self.limite), "visibility": "public"},
            {"Authorization": f"Bearer {settings.MASTODON_TOKEN}"},
        )
        return r.get("url", "publicado")


class Bluesky(Red):
    clave, nombre, limite = "bluesky", "Bluesky", 300

    def configurada(self):
        return bool(settings.BLUESKY_HANDLE and settings.BLUESKY_APP_PASSWORD)

    def enviar(self, texto, imagen=""):
        sesion = _http_json(
            "https://bsky.social/xrpc/com.atproto.server.createSession",
            {"identifier": settings.BLUESKY_HANDLE, "password": settings.BLUESKY_APP_PASSWORD},
        )
        r = _http_json(
            "https://bsky.social/xrpc/com.atproto.repo.createRecord",
            {
                "repo": sesion["did"],
                "collection": "app.bsky.feed.post",
                "record": {
                    "$type": "app.bsky.feed.post",
                    "text": _recortar(texto, self.limite),
                    "createdAt": datetime.now(dt_tz.utc).isoformat().replace("+00:00", "Z"),
                },
            },
            {"Authorization": f"Bearer {sesion['accessJwt']}"},
        )
        return r.get("uri", "publicado")


REDES = {r.clave: r for r in (Telegram(), Discord(), Mastodon(), Bluesky())}


def modo_red(red):
    if settings.SOCIAL_DRY_RUN:
        return "simulado"
    return "real" if red.configurada() else "no_configurada"


def info_redes():
    return [{"clave": r.clave, "nombre": r.nombre, "modo": modo_red(r)} for r in REDES.values()]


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
                log.info("[SIMULADO %s] %s", red.nombre, texto.replace("\n", " | "))
                pub.estado, pub.detalle = "simulada", "Modo simulación activo (SOCIAL_DRY_RUN=1)"
            elif not red.configurada():
                pub.estado, pub.detalle = "no_configurada", "Faltan credenciales en el .env"
            else:
                try:
                    pub.detalle = red.enviar(texto, noticia.imagen)
                    pub.estado = "publicada"
                except ErrorRed as e:
                    log.warning("Fallo al publicar en %s: %s", red.nombre, e)
                    pub.estado, pub.detalle = "error", str(e)
                except Exception as e:  # noqa: BLE001 - no debe tumbar el hilo
                    log.exception("Error inesperado en %s", red.nombre)
                    pub.estado, pub.detalle = "error", f"Error inesperado: {e}"
            pub.save()
    finally:
        close_old_connections()


def lanzar_publicacion(noticia_id):
    threading.Thread(target=publicar_noticia, args=(noticia_id,), daemon=True).start()
