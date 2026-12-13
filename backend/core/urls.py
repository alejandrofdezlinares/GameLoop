
from django.urls import path

from . import views, perfil

urlpatterns = [
    # Salud
    path("salud/", views.salud),

    # Autenticación
    path("auth/registro/", views.registro),
    path("auth/login/", views.login),
    path("auth/yo/", views.yo),

    # Perfil
    path("perfil/", perfil.perfil),
    path("perfil/password/", perfil.cambiar_password),

    # Grupos
    path("grupos/", views.grupos),
    path("grupos/<int:grupo_id>/unirse/", views.grupo_unirse),
    path("grupos/<int:grupo_id>/salir/", views.grupo_salir),

    # Temas
    path("temas/", views.temas),

    # Redes sociales
    path("redes/", views.redes_disponibles),

    # Noticias
    path("noticias/", views.noticias),
    path("noticias/<int:noticia_id>/", views.noticia_detalle),
    path("noticias/<int:noticia_id>/publicaciones/", views.noticia_publicaciones),
    path("noticias/<int:noticia_id>/reaccion/", views.noticia_reaccion),
    path("noticias/<int:noticia_id>/comentarios/", views.noticia_comentarios),

    # Amigos
    path("amigos/", views.amigos),
    path("amigos/solicitar/", views.amistad_solicitar),
    path("amigos/solicitudes/<int:amistad_id>/", views.amistad_responder),
    path("amigos/<int:usuario_id>/eliminar/", views.amistad_eliminar),

    # Buscar usuarios
    path("usuarios/", views.usuarios_buscar),
]
