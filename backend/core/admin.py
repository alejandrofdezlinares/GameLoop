from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (Amistad, Comentario, Grupo, Juego, Noticia, Pertenencia,
                     Publicacion, Reaccion, Usuario)


@admin.register(Usuario)
class UsuarioAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("GameLoop", {"fields": ("foto_perfil", "biografia", "ultima_actividad")}),)


for modelo in (Amistad, Comentario, Grupo, Juego, Noticia, Pertenencia, Publicacion, Reaccion):
    admin.site.register(modelo)
