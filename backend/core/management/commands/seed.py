"""Datos de demostración para GameLoop (idempotente: no hace nada si ya hay usuarios)."""
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core.models import (Amistad, Comentario, Grupo, Juego, Noticia,
                         Pertenencia, Reaccion, Usuario)

PASSWORD = "GameLoopDemo123!"

JUEGOS = [
    ("Zelda: Echoes of Time", "Aventura", "Explora un mundo abierto lleno de mazmorras."),
    ("Rocket Arena", "Deportes", "Fútbol con coches a toda velocidad."),
    ("Dungeon Forge", "RPG", "Rol por turnos con crafteo y mazmorras aleatorias."),
    ("Neon Racers", "Carreras", "Arcade de carreras con estética synthwave."),
    ("Stellar Frontier", "Estrategia", "Construye tu imperio galáctico."),
    ("Pixel Quest", "Indie", "Plataformas retro con mucha historia."),
]

GRUPOS = [
    ("Aventureros", "Para los amantes de las aventuras y el mundo abierto.", "Zelda: Echoes of Time"),
    ("Liga Rocket", "Torneos semanales de Rocket Arena.", "Rocket Arena"),
    ("Taberna del RPG", "Builds, teorías y partidas de rol.", "Dungeon Forge"),
    ("Speed Club", "Rutas, tiempos y setups de coches.", "Neon Racers"),
    ("Indies y más", "Descubre joyas independientes.", "Pixel Quest"),
]

USUARIOS = [
    ("ana", "Me encantan los videojuegos de aventuras."),
    ("carlos", "Jugador de RPG y fan del pixel art."),
    ("lucia", "Speedrunner los fines de semana."),
    ("marcos", "Streamer a ratos, jugador siempre."),
    ("sara", "Colecciono consolas retro."),
    ("dani", "Estratega de sofá."),
]

NOTICIAS = [
    ("Nuevo parche 1.4 para Rocket Arena", "Llegan nuevos mapas, ajustes de balance y un modo 3 contra 3 para la liga.", "Rocket Arena", "Liga Rocket"),
    ("Dungeon Forge anuncia su expansión", "La expansión «Forjas Olvidadas» añade 40 horas de contenido y un nuevo sistema de crafteo.", "Dungeon Forge", "Taberna del RPG"),
    ("Consejos para mejorar en Neon Racers", "Frena antes de la curva, nunca en ella. Y cuidado con el turbo en el último sector.", "Neon Racers", "Speed Club"),
    ("Pixel Quest recibe su modo cooperativo", "Ya puedes completar toda la aventura con un amigo en local o en línea.", "Pixel Quest", "Indies y más"),
    ("Echoes of Time: todos los secretos del mapa", "Recopilamos los 12 secretos mejor escondidos que casi nadie ha encontrado.", "Zelda: Echoes of Time", "Aventureros"),
    ("Stellar Frontier: guía de apertura", "Cómo expandirte rápido sin quedarte sin recursos en los primeros 20 turnos.", "Stellar Frontier", None),
]

COMENTARIOS = ["¡Qué ganas de probarlo!", "Gran noticia, gracias por compartirla.", "Yo ya lo tengo y es una pasada.", "¿Alguien para jugar esta noche?", "Totalmente de acuerdo."]


class Command(BaseCommand):
    help = "Carga datos de demostración (usuarios, grupos, noticias, amistades)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Cargar aunque ya existan usuarios")

    @transaction.atomic
    def handle(self, *args, **opts):
        if Usuario.objects.exists() and not opts["force"]:
            self.stdout.write("Ya hay datos: no se carga la demo (usa --force para añadirla igualmente).")
            return
        rnd = random.Random(7)
        ahora = timezone.now()

        usuarios = []
        for i, (nombre, bio) in enumerate(USUARIOS):
            u, _ = Usuario.objects.get_or_create(username=nombre, defaults={
                "email": f"{nombre}@gameloop.com", "biografia": bio,
                "ultima_actividad": ahora - timedelta(minutes=rnd.choice([0, 1, 90, 400, 3000]))})
            u.set_password(PASSWORD)
            u.save()
            usuarios.append(u)

        juegos = {n: Juego.objects.get_or_create(nombre=n, defaults={"genero": g, "descripcion": d})[0] for n, g, d in JUEGOS}
        grupos = {}
        for nombre, desc, juego in GRUPOS:
            g, _ = Grupo.objects.get_or_create(nombre=nombre, defaults={"descripcion": desc, "juego": juegos[juego]})
            grupos[nombre] = g
            for u in rnd.sample(usuarios[1:], 3):
                Pertenencia.objects.get_or_create(usuario=u, grupo=g)

        ana = usuarios[0]
        # Ana es amiga de casi todos y tiene una solicitud pendiente de Dani.
        for amigo in usuarios[1:5]:
            Amistad.objects.get_or_create(usuario_origen=ana, usuario_destino=amigo,
                                          defaults={"estado": "aceptada", "fecha_aceptacion": ahora})
        Amistad.objects.get_or_create(usuario_origen=usuarios[5], usuario_destino=ana)
        for nombre in ("Aventureros", "Liga Rocket", "Taberna del RPG"):
            Pertenencia.objects.get_or_create(usuario=ana, grupo=grupos[nombre])

        for i, (titulo, cont, juego, grupo) in enumerate(NOTICIAS):
            autor = usuarios[i % len(usuarios)]
            n = Noticia.objects.create(titulo=titulo, contenido=cont, autor=autor, juego=juegos[juego],
                                       grupo=grupos[grupo] if grupo else None)
            Noticia.objects.filter(pk=n.pk).update(fecha_publicacion=ahora - timedelta(hours=(len(NOTICIAS) - i) * 5))
            for u in rnd.sample(usuarios, 3):
                Reaccion.objects.create(usuario=u, noticia=n, tipo=rnd.choice(["me_gusta", "me_gusta", "no_me_gusta"]))
            for u in rnd.sample(usuarios, 2):
                Comentario.objects.create(usuario=u, noticia=n, contenido=rnd.choice(COMENTARIOS))

        self.stdout.write(self.style.SUCCESS(f"Demo cargada. Entra con «ana» / «{PASSWORD}»."))
