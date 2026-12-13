from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.utils import timezone

SEGUNDOS_EN_LINEA = 120


class Usuario(AbstractUser):
    email = models.EmailField("correo electrónico", unique=True)
    foto_perfil = models.URLField(blank=True)
    biografia = models.TextField(blank=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    ultima_actividad = models.DateTimeField(null=True, blank=True)

    @property
    def en_linea(self):
        if not self.ultima_actividad:
            return False
        return timezone.now() - self.ultima_actividad < timedelta(seconds=SEGUNDOS_EN_LINEA)

    def __str__(self):
        return self.username


class Juego(models.Model):
    """Los juegos hacen de «temas» en la columna izquierda."""

    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True)
    genero = models.CharField(max_length=50, blank=True)
    imagen = models.URLField(blank=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Grupo(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    imagen = models.URLField(blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    juego = models.ForeignKey(Juego, null=True, blank=True, on_delete=models.SET_NULL, related_name="grupos")
    usuarios = models.ManyToManyField(Usuario, through="Pertenencia", related_name="grupos")

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Pertenencia(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    grupo = models.ForeignKey(Grupo, on_delete=models.CASCADE)
    rol = models.CharField(max_length=30, default="miembro")
    fecha_union = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["usuario", "grupo"], name="pertenencia_unica")]

    def __str__(self):
        return f"{self.usuario} - {self.grupo}"


class Noticia(models.Model):
    titulo = models.CharField(max_length=200)
    contenido = models.TextField()
    imagen = models.URLField(blank=True)
    fecha_publicacion = models.DateTimeField(auto_now_add=True)
    autor = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="noticias")
    grupo = models.ForeignKey(Grupo, null=True, blank=True, on_delete=models.SET_NULL, related_name="noticias")
    juego = models.ForeignKey(Juego, null=True, blank=True, on_delete=models.SET_NULL, related_name="noticias")

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.titulo


class Comentario(models.Model):
    contenido = models.TextField()
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    noticia = models.ForeignKey(Noticia, on_delete=models.CASCADE, related_name="comentarios")

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.contenido[:50]


class Reaccion(models.Model):
    TIPO_CHOICES = [("me_gusta", "Me gusta"), ("no_me_gusta", "No me gusta")]

    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    noticia = models.ForeignKey(Noticia, on_delete=models.CASCADE, related_name="reacciones")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["usuario", "noticia"], name="reaccion_unica")]

    def __str__(self):
        return f"{self.usuario}: {self.tipo}"


class Amistad(models.Model):
    ESTADOS = [("pendiente", "Pendiente"), ("aceptada", "Aceptada")]

    usuario_origen = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="amistades_enviadas")
    usuario_destino = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="amistades_recibidas")
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")
    fecha_solicitud = models.DateTimeField(auto_now_add=True)
    fecha_aceptacion = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["usuario_origen", "usuario_destino"], name="amistad_unica"),
            models.CheckConstraint(condition=~Q(usuario_origen=models.F("usuario_destino")), name="amistad_no_consigo_mismo"),
        ]

    def __str__(self):
        return f"{self.usuario_origen} -> {self.usuario_destino} ({self.estado})"


class Publicacion(models.Model):
    """Resultado de publicar una noticia en una red social externa."""

    ESTADOS = [
        ("pendiente", "Pendiente"),
        ("publicada", "Publicada"),
        ("simulada", "Simulada"),
        ("no_configurada", "No configurada"),
        ("error", "Error"),
    ]

    noticia = models.ForeignKey(Noticia, on_delete=models.CASCADE, related_name="publicaciones")
    red = models.CharField(max_length=20)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")
    detalle = models.TextField(blank=True)
    fecha = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["noticia", "red"], name="publicacion_unica")]

    def __str__(self):
        return f"{self.noticia_id} -> {self.red}: {self.estado}"


def amigos_de(usuario):
    """Usuarios con amistad aceptada con `usuario`."""
    pares = Amistad.objects.filter(estado="aceptada").filter(
        Q(usuario_origen=usuario) | Q(usuario_destino=usuario)
    ).values_list("usuario_origen_id", "usuario_destino_id")
    ids = {i for par in pares for i in par} - {usuario.id}
    return Usuario.objects.filter(id__in=ids)
