
/* GameLoop · front (JavaScript sin dependencias). Habla con la API en /api/ */
(() => {
    'use strict';

    // ------------------------------------------------------------ utilidades
    const $ = (sel, raiz = document) => raiz.querySelector(sel);
    const $$ = (sel, raiz = document) => [...raiz.querySelectorAll(sel)];
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
        ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const urlSegura = (u) => /^https?:\/\//i.test(u || '') ? u : '';

    const guardar = {
        leer: () => { try { return localStorage.getItem('gameloop.token'); } catch { return null; } },
        poner: (t) => { try { localStorage.setItem('gameloop.token', t); } catch { /* sin almacenamiento */ } },
        quitar: () => { try { localStorage.removeItem('gameloop.token'); } catch { /* idem */ } },
    };

    const NOMBRE_ESTADO = {
        publicada: 'Publicada', simulada: 'Simulada', no_configurada: 'Sin configurar',
        error: 'Error', pendiente: 'Enviando…',
    };
    const NOMBRE_MODO = { real: 'activa', simulado: 'simulación', no_configurada: 'sin configurar' };

    const estado = {
        token: guardar.leer(),
        usuario: null,
        grupos: [], temas: [], redes: [],
        filtro: { scope: 'todas', grupo: null, juego: null },
        noticias: [], hayMas: false,
        temporizador: null,
    };

    class ErrorApi extends Error {
        constructor(mensaje, status, campos) {
            super(mensaje);
            this.status = status;
            this.campos = campos || {};
        }
    }

    async function api(ruta, { method = 'GET', body } = {}) {
        const cabeceras = { 'Content-Type': 'application/json' };

        if (estado.token) {
            cabeceras.Authorization = `Bearer ${estado.token}`;
        }

        let r;

        try {
            r = await fetch(`/api${ruta}`, {
                method,
                headers: cabeceras,
                body: body !== undefined ? JSON.stringify(body) : undefined
            });
        } catch {
            throw new ErrorApi('No se pudo conectar con el servidor', 0);
        }

        let datos = {};

        try {
            datos = await r.json();
        } catch { /* sin cuerpo */ }

        if (r.status === 401 && estado.token && !ruta.startsWith('/auth/')) {
            cerrarSesion('Tu sesión ha caducado, vuelve a entrar.');
            throw new ErrorApi('Sesión caducada', 401);
        }

        if (!r.ok) {
            throw new ErrorApi(datos.error || 'Error inesperado', r.status, datos.campos);
        }

        return datos;
    }

    function aviso(texto, mal = false) {
        const div = document.createElement('div');
        div.className = `aviso${mal ? ' mal' : ''}`;
        div.textContent = texto;
        $('#avisos').append(div);
        setTimeout(() => div.remove(), 4500);
    }

    function hace(iso) {
        const seg = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);

        if (seg < 60) return 'hace un momento';

        const m = Math.floor(seg / 60);
        if (m < 60) return `hace ${m} min`;

        const h = Math.floor(m / 60);
        if (h < 24) return `hace ${h} h`;

        const d = Math.floor(h / 24);
        return d < 30 ? `hace ${d} d` : new Date(iso).toLocaleDateString('es-ES');
    }

    function avatar(u, pequeno = false) {
        const clase = `avatar${pequeno ? ' peq' : ''}`;
        const foto = urlSegura(u.foto);

        if (foto) {
            return `<img class="${clase}" src="${esc(foto)}" alt="" referrerpolicy="no-referrer">`;
        }

        let h = 0;

        for (const c of u.username) {
            h = (h * 31 + c.charCodeAt(0)) >>> 0;
        }

        return `<span class="${clase} av-${h % 6}">${esc(u.username.slice(0, 1))}</span>`;
    }

    function mostrarErrores(form, campos = {}, general = '') {
        $$('[data-error]', form).forEach((el) => {
            const clave = el.dataset.error;
            el.textContent = clave === 'general' ? general : (campos[clave] || '');
        });
    }

    // ----------------------------------------------------------- pantallas
    function mostrarAuth(mensaje) {
        $('#app').hidden = true;
        $('#auth').hidden = false;

        cambiarTab('login');

        if (mensaje) {
            mostrarErrores($('#form-login'), {}, mensaje);
        }
    }

    function cerrarSesion(mensaje) {
        guardar.quitar();

        estado.token = null;
        estado.usuario = null;

        clearInterval(estado.temporizador);

        mostrarAuth(mensaje);
    }

    async function iniciarApp() {
        $('#auth').hidden = true;
        $('#app').hidden = false;

        $('#yo-avatar').innerHTML = avatar(estado.usuario, true);
        $('#yo-nombre').textContent = estado.usuario.username;

        await Promise.all([
            cargarGrupos(),
            cargarTemas(),
            cargarRedes(),
            cargarAmigos(),
            cargarNoticias(true)
        ]);

        irANoticiaDelEnlace();

        clearInterval(estado.temporizador);
        estado.temporizador = setInterval(cargarAmigos, 30000);
    }

    async function arrancar() {
        if (estado.token) {
            try {
                estado.usuario = (await api('/auth/yo/')).usuario;
                return iniciarApp();
            } catch { /* cae al login */ }
        }

        mostrarAuth();
    }

    // -------------------------------------------------------- login/registro
    function cambiarTab(nombre) {
        $$('.tab').forEach((t) => {
            t.classList.toggle('activa', t.dataset.tab === nombre);
        });

        $('#form-login').hidden = nombre !== 'login';
        $('#form-registro').hidden = nombre !== 'registro';
    }

    async function enviarAuth(evento, ruta, cuerpo) {
        evento.preventDefault();

        const form = evento.target;
        const boton = $('button[type=submit]', form);

        mostrarErrores(form);
        boton.disabled = true;

        try {
            const r = await api(ruta, {
                method: 'POST',
                body: cuerpo
            });

            estado.token = r.token;
            guardar.poner(r.token);
            estado.usuario = r.usuario;

            form.reset();

            await iniciarApp();
        } catch (e) {
            mostrarErrores(
                form,
                e.campos,
                Object.keys(e.campos).length ? '' : e.message
            );
        } finally {
            boton.disabled = false;
        }
    }

    // ------------------------------------------------------- perfil de usuario

    function pintarAvatarPerfil() {
        const form = $('#form-perfil');

        if (!form) return;

        const usuario = {
            username: form.elements.username.value.trim() || estado.usuario?.username || 'U',
            foto: form.elements.foto.value.trim(),
        };

        $('#perfil-avatar-preview').innerHTML = avatar(usuario, false);
    }

    async function abrirPerfil() {
        const modal = $('#modal-perfil');

        if (!modal || !estado.usuario) return;

        try {
            const r = await api('/perfil/');
            const f = $('#form-perfil');

            f.elements.username.value = r.perfil.username || '';
            f.elements.email.value = r.perfil.email || '';
            f.elements.foto.value = r.perfil.foto || '';
            f.elements.biografia.value = r.perfil.biografia || '';

            $('#form-password').reset();

            mostrarErrores(f);
            mostrarErrores($('#form-password'));

            pintarAvatarPerfil();

            modal.hidden = false;

            $('input[name="username"]', f).focus();
        } catch (e) {
            if (e.status !== 401) {
                aviso(e.message, true);
            }
        }
    }

    function cerrarPerfil() {
        const modal = $('#modal-perfil');

        if (!modal || modal.hidden) return;

        modal.hidden = true;

        mostrarErrores($('#form-perfil'));
        mostrarErrores($('#form-password'));

        $('#btn-perfil')?.focus();
    }

    function aplicarPerfil(perfil) {
        estado.usuario = {
            ...estado.usuario,
            ...perfil
        };

        // Actualizar usuario de la cabecera.
        $('#yo-avatar').innerHTML = avatar(estado.usuario, true);
        $('#yo-nombre').textContent = estado.usuario.username;

        pintarAvatarPerfil();

        // Actualizar también las noticias publicadas por el usuario actual.
        estado.noticias.forEach((noticia) => {
            if (noticia.autor?.id !== estado.usuario.id) return;

            noticia.autor.username = estado.usuario.username;
            noticia.autor.foto = estado.usuario.foto;

            const tarjeta = $(`#noticia-${noticia.id}`);

            if (!tarjeta) return;

            const cabecera = $('.noticia-cab', tarjeta);

            if (cabecera?.firstElementChild) {
                cabecera.firstElementChild.outerHTML = avatar(noticia.autor);
            }

            const nombre = $('.noticia-autor', tarjeta);

            if (nombre) {
                nombre.textContent = estado.usuario.username;
            }
        });
    }

    async function guardarPerfil(evento) {
        evento.preventDefault();

        const form = evento.target;
        const boton = $('button[type="submit"]', form);
        const e = form.elements;

        const cuerpo = {
            username: e.username.value.trim(),
            email: e.email.value.trim(),
            foto: e.foto.value.trim(),
            biografia: e.biografia.value.trim(),
        };

        mostrarErrores(form);
        boton.disabled = true;

        try {
            const r = await api('/perfil/', {
                method: 'PUT',
                body: cuerpo
            });

            aplicarPerfil(r.perfil);

            aviso('Perfil actualizado correctamente');

            cerrarPerfil();
        } catch (err) {
            mostrarErrores(
                form,
                err.campos,
                Object.keys(err.campos).length ? '' : err.message
            );
        } finally {
            boton.disabled = false;
        }
    }

    async function guardarPassword(evento) {
        evento.preventDefault();

        const form = evento.target;
        const boton = $('button[type="submit"]', form);
        const e = form.elements;

        const cuerpo = {
            password_actual: e.password_actual.value,
            password_nueva: e.password_nueva.value,
            password_confirmacion: e.password_confirmacion.value,
        };

        mostrarErrores(form);
        boton.disabled = true;

        try {
            const r = await api('/perfil/password/', {
                method: 'POST',
                body: cuerpo
            });

            // La contraseña cambia y también se renueva el token de sesión.
            estado.token = r.token;
            guardar.poner(r.token);

            form.reset();

            aviso('Contraseña actualizada correctamente');
        } catch (err) {
            mostrarErrores(
                form,
                err.campos,
                Object.keys(err.campos).length ? '' : err.message
            );
        } finally {
            boton.disabled = false;
        }
    }

    // ------------------------------------------------- columna izquierda
    async function cargarGrupos() {
        estado.grupos = (await api('/grupos/')).grupos;

        pintarGrupos();
        pintarSelectores();
    }

    async function cargarTemas() {
        estado.temas = (await api('/temas/')).temas;

        pintarTemas();
        pintarSelectores();
    }

    function pintarGrupos() {
        const f = estado.filtro;

        const fila = (g, boton) => `
            <li class="grupo-fila">
                <button class="nav-item${f.grupo === g.id ? ' activo' : ''}" data-action="filtro-grupo" data-id="${g.id}" title="${esc(g.descripcion)}">
                    <span>👥 ${esc(g.nombre)}</span><small>${g.miembros}</small>
                </button>${boton}
            </li>`;

        const mis = estado.grupos.filter((g) => g.unido);
        const otros = estado.grupos.filter((g) => !g.unido);

        $('#mis-grupos').innerHTML = mis.length
            ? mis.map((g) => fila(g, `<button class="btn btn-suave btn-mini" data-action="salir-grupo" data-id="${g.id}" title="Salir del grupo">✕</button>`)).join('')
            : '<li class="vacio">Aún no estás en ningún grupo.</li>';

        $('#otros-grupos').innerHTML = otros.length
            ? otros.map((g) => fila(g, `<button class="btn btn-suave btn-mini" data-action="unirse-grupo" data-id="${g.id}">Unirme</button>`)).join('')
            : '<li class="vacio">Ya estás en todos los grupos.</li>';

        $$('[data-action="filtro"]').forEach((b) => {
            b.classList.toggle('activo', !f.grupo && !f.juego && b.dataset.scope === f.scope);
        });
    }

    function pintarTemas() {
        $('#temas').innerHTML = estado.temas.map((t) =>
            `<button class="chip${estado.filtro.juego === t.id ? ' activo' : ''}" data-action="filtro-tema" data-id="${t.id}" title="${esc(t.genero)}">${esc(t.nombre)}</button>`
        ).join('') || '<span class="vacio">Sin temas todavía.</span>';
    }

    function pintarSelectores() {
        const form = $('#form-noticia');
        const g = form.elements.grupo;
        const j = form.elements.juego;

        const gPrev = g.value;
        const jPrev = j.value;

        g.innerHTML = '<option value="">Sin grupo (público)</option>' + estado.grupos.filter((x) => x.unido)
            .map((x) => `<option value="${x.id}">${esc(x.nombre)}</option>`).join('');

        j.innerHTML = '<option value="">Sin tema</option>' + estado.temas
            .map((x) => `<option value="${x.id}">${esc(x.nombre)}</option>`).join('');

        g.value = gPrev;
        j.value = jPrev;
    }

    async function cargarRedes() {
        estado.redes = (await api('/redes/')).redes;

        $('#redes-opciones').innerHTML = '<div class="redes-lista">' + estado.redes.map((r) => `
            <label class="${r.modo === 'no_configurada' ? 'inactiva' : ''}" title="${r.modo === 'no_configurada' ? 'Faltan credenciales en el .env' : ''}">
                <input type="checkbox" name="redes" value="${esc(r.clave)}" ${r.modo === 'no_configurada' ? 'disabled' : ''}>
                ${esc(r.nombre)} <span class="badge">${NOMBRE_MODO[r.modo]}</span>
            </label>`).join('') + '</div>';
    }

    // ------------------------------------------------------------ noticias
    function urlNoticias(antes) {
        const p = new URLSearchParams();
        const f = estado.filtro;

        if (f.grupo) p.set('grupo', f.grupo);
        if (f.juego) p.set('juego', f.juego);

        if (!f.grupo && !f.juego && f.scope === 'mis_grupos') {
            p.set('scope', 'mis_grupos');
        }

        if (antes) p.set('antes', antes);

        return `/noticias/?${p}`;
    }

    async function cargarNoticias(reiniciar) {
        const antes = !reiniciar && estado.noticias.length
            ? estado.noticias[estado.noticias.length - 1].id
            : null;

        const r = await api(urlNoticias(antes));

        estado.noticias = reiniciar
            ? r.noticias
            : estado.noticias.concat(r.noticias);

        estado.hayMas = r.hay_mas;

        pintarFeed();
        pintarFiltro();
    }

    function pintarFiltro() {
        const f = estado.filtro;
        const barra = $('#barra-filtro');
        const partes = [];

        if (f.grupo) {
            partes.push(`grupo «${(estado.grupos.find((g) => g.id === f.grupo) || {}).nombre || ''}»`);
        }

        if (f.juego) {
            partes.push(`tema «${(estado.temas.find((t) => t.id === f.juego) || {}).nombre || ''}»`);
        }

        if (!partes.length && f.scope === 'mis_grupos') {
            partes.push('solo mis grupos');
        }

        barra.hidden = !partes.length;

        if (partes.length) {
            barra.innerHTML = `<span>Mostrando: ${esc(partes.join(' · '))}</span><button class="btn btn-suave btn-mini" data-action="quitar-filtro">Quitar filtro</button>`;
        }

        pintarGrupos();
        pintarTemas();
    }

    function accionesHtml(n) {
        return `
            <button class="accion${n.mi_reaccion === 'me_gusta' ? ' mia' : ''}" data-action="reaccion" data-tipo="me_gusta">👍 ${n.me_gusta}</button>
            <button class="accion${n.mi_reaccion === 'no_me_gusta' ? ' mia' : ''}" data-action="reaccion" data-tipo="no_me_gusta">👎 ${n.no_me_gusta}</button>
            <button class="accion" data-action="comentarios">💬 ${n.comentarios}</button>`;
    }

    function badgesHtml(pubs) {
        const nombres = Object.fromEntries(estado.redes.map((r) => [r.clave, r.nombre]));

        return pubs.map((p) =>
            `<span class="badge est-${esc(p.estado)}" title="${esc(p.detalle)}">${esc(nombres[p.red] || p.red)} · ${NOMBRE_ESTADO[p.estado] || esc(p.estado)}</span>`
        ).join('');
    }

    function noticiaHtml(n) {
        const img = urlSegura(n.imagen);

        return `
        <article class="tarjeta noticia" id="noticia-${n.id}" data-id="${n.id}">
            <div class="noticia-cab">
                ${avatar(n.autor)}
                <div>
                    <div class="noticia-autor">${esc(n.autor.username)}</div>
                    <div class="noticia-meta">
                        <span>${hace(n.fecha)}</span>
                        ${n.grupo ? `<span class="etiqueta">👥 ${esc(n.grupo.nombre)}</span>` : ''}
                        ${n.juego ? `<span class="etiqueta">🎮 ${esc(n.juego.nombre)}</span>` : ''}
                    </div>
                </div>
                ${n.es_mia ? '<button class="btn btn-suave btn-mini" data-action="borrar-noticia" title="Borrar noticia">🗑</button>' : ''}
            </div>
            <h3>${esc(n.titulo)}</h3>
            <p class="noticia-texto">${esc(n.contenido)}</p>
            ${img ? `<img class="noticia-img" src="${esc(img)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ''}
            <div class="badges">${badgesHtml(n.publicaciones)}</div>
            <div class="acciones">${accionesHtml(n)}</div>
            <div class="comentarios" hidden></div>
        </article>`;
    }

    function pintarFeed() {
        $('#feed').innerHTML = estado.noticias.length
            ? estado.noticias.map(noticiaHtml).join('')
            : '<section class="tarjeta noticia"><p class="vacio">No hay noticias todavía. ¡Publica la primera!</p></section>';

        $('#mas').hidden = !estado.hayMas;
    }

    const tarjetaDe = (el) => el.closest('.noticia');
    const noticiaDe = (el) => estado.noticias.find((n) => n.id === Number(tarjetaDe(el)?.dataset.id));

    async function reaccionar(boton) {
        const n = noticiaDe(boton);

        const nueva = await api(`/noticias/${n.id}/reaccion/`, {
            method: 'POST',
            body: { tipo: boton.dataset.tipo }
        });

        Object.assign(n, {
            me_gusta: nueva.me_gusta,
            no_me_gusta: nueva.no_me_gusta,
            mi_reaccion: nueva.mi_reaccion
        });

        $('.acciones', tarjetaDe(boton)).innerHTML = accionesHtml(n);
    }

    function comentariosHtml(lista) {
        const items = lista.map((c) => `
            <div class="comentario">${avatar(c.usuario, true)}
                <div class="comentario-cuerpo"><strong>${esc(c.usuario.username)}</strong> <small>${hace(c.fecha)}</small><br>${esc(c.contenido)}</div>
            </div>`).join('');

        return `${items}
            <form class="form-linea" data-form="comentario">
                <input name="contenido" placeholder="Escribe un comentario…" maxlength="1000" required aria-label="Comentario">
                <button class="btn btn-suave" type="submit">Enviar</button>
            </form>`;
    }

    async function alternarComentarios(boton) {
        const tarjeta = tarjetaDe(boton);
        const panel = $('.comentarios', tarjeta);

        if (!panel.hidden) {
            panel.hidden = true;
            return;
        }

        const n = noticiaDe(boton);

        panel.innerHTML = comentariosHtml(
            (await api(`/noticias/${n.id}/comentarios/`)).comentarios
        );

        panel.hidden = false;
        $('input', panel).focus();
    }

    async function enviarComentario(evento) {
        evento.preventDefault();

        const form = evento.target;
        const tarjeta = tarjetaDe(form);
        const n = noticiaDe(form);
        const contenido = form.elements.contenido.value.trim();

        if (!contenido) return;

        const r = await api(`/noticias/${n.id}/comentarios/`, {
            method: 'POST',
            body: { contenido }
        });

        n.comentarios = r.comentarios.length;

        $('.comentarios', tarjeta).innerHTML = comentariosHtml(r.comentarios);
        $('.acciones', tarjeta).innerHTML = accionesHtml(n);

        $('.comentarios input', tarjeta).focus();
    }

    async function borrarNoticia(boton) {
        if (!confirm('¿Seguro que quieres borrar esta noticia?')) return;

        const n = noticiaDe(boton);

        await api(`/noticias/${n.id}/`, {
            method: 'DELETE'
        });

        estado.noticias = estado.noticias.filter((x) => x.id !== n.id);

        tarjetaDe(boton).remove();

        aviso('Noticia borrada');
    }

    async function publicarNoticia(evento) {
        evento.preventDefault();

        const form = evento.target;
        const boton = $('button[type=submit]', form);
        const e = form.elements;

        const cuerpo = {
            titulo: e.titulo.value,
            contenido: e.contenido.value,
            imagen: e.imagen.value.trim(),
            grupo: e.grupo.value || null,
            juego: e.juego.value || null,
            redes: $$('input[name=redes]:checked', form).map((c) => c.value),
        };

        mostrarErrores(form);
        boton.disabled = true;

        try {
            const n = await api('/noticias/', {
                method: 'POST',
                body: cuerpo
            });

            estado.noticias.unshift(n);

            pintarFeed();
            form.reset();
            pintarSelectores();

            const nRedes = n.publicaciones.length;

            aviso(
                nRedes
                    ? `Noticia publicada. Enviando a ${nRedes} ${nRedes === 1 ? 'red' : 'redes'}…`
                    : 'Noticia publicada'
            );

            if (nRedes) seguirPublicaciones(n.id);

            cargarTemas();
        } catch (err) {
            mostrarErrores(
                form,
                err.campos,
                Object.keys(err.campos).length ? '' : err.message
            );
        } finally {
            boton.disabled = false;
        }
    }

    function seguirPublicaciones(id, esperas = [1500, 3500, 7000, 15000]) {
        const [espera, ...resto] = esperas;

        if (espera === undefined) return;

        setTimeout(async () => {
            try {
                const { publicaciones } = await api(`/noticias/${id}/publicaciones/`);

                const n = estado.noticias.find((x) => x.id === id);

                if (!n) return;

                n.publicaciones = publicaciones;

                const caja = $(`#noticia-${id} .badges`);

                if (caja) {
                    caja.innerHTML = badgesHtml(publicaciones);
                }

                if (publicaciones.some((p) => p.estado === 'pendiente')) {
                    seguirPublicaciones(id, resto);
                }
            } catch { /* se ignora: es solo informativo */ }
        }, espera);
    }

    async function irANoticiaDelEnlace() {
        const m = location.hash.match(/^#noticia-(\d+)$/);

        if (!m) return;

        const id = Number(m[1]);

        if (!estado.noticias.some((n) => n.id === id)) {
            try {
                estado.noticias.unshift(await api(`/noticias/${id}/`));
                pintarFeed();
            } catch {
                return;
            }
        }

        $(`#noticia-${id}`)?.scrollIntoView({
            behavior: 'smooth',
            block: 'center'
        });
    }

    // ----------------------------------------------------- columna derecha
    async function cargarAmigos() {
        let r;

        try {
            r = await api('/amigos/');
        } catch {
            return;
        }

        const conectados = r.amigos.filter((a) => a.en_linea);
        const fuera = r.amigos.filter((a) => !a.en_linea);

        const fila = (a, texto) => `
            <li>
                <span class="${a.en_linea ? 'puntito' : ''}">${avatar(a, true)}</span>
                <div class="amigo-info"><strong>${esc(a.username)}</strong><small>${texto}</small></div>
            </li>`;

        $('#n-conectados').textContent = conectados.length;

        $('#amigos-conectados').innerHTML = conectados.length
            ? conectados.map((a) => fila(a, 'En línea')).join('')
            : '<li class="vacio">Nadie conectado ahora.</li>';

        $('#amigos-desconectados').innerHTML = fuera.length
            ? fuera.map((a) => fila(a, a.visto ? `Visto ${hace(a.visto)}` : 'Sin actividad')).join('')
            : '<li class="vacio">Sin amigos desconectados.</li>';

        $('#tarjeta-solicitudes').hidden = !r.solicitudes.length;

        $('#solicitudes').innerHTML = r.solicitudes.map((s) => `
            <li>${avatar(s.usuario, true)}
                <div class="amigo-info"><strong>${esc(s.usuario.username)}</strong></div>
                <div class="fila-botones">
                    <button class="btn btn-principal btn-mini" data-action="responder" data-id="${s.id}" data-accion="aceptar" title="Aceptar">✓</button>
                    <button class="btn btn-suave btn-mini" data-action="responder" data-id="${s.id}" data-accion="rechazar" title="Rechazar">✕</button>
                </div>
            </li>`).join('');
    }

    let esperaBusqueda;

    function buscarUsuarios() {
        clearTimeout(esperaBusqueda);

        const q = $('#buscar-usuarios').value.trim();
        const lista = $('#resultados-usuarios');

        if (q.length < 2) {
            lista.innerHTML = '';
            return;
        }

        esperaBusqueda = setTimeout(async () => {
            const { usuarios } = await api(`/usuarios/?q=${encodeURIComponent(q)}`);

            const boton = (u) => ({
                amigo: '<small>Amigo ✓</small>',
                enviada: '<small>Enviada</small>',
                recibida: `<button class="btn btn-principal btn-mini" data-action="anadir" data-id="${u.id}">Aceptar</button>`,
                ninguna: `<button class="btn btn-suave btn-mini" data-action="anadir" data-id="${u.id}">Añadir</button>`,
            })[u.relacion];

            lista.innerHTML = usuarios.length
                ? usuarios.map((u) => `<li>${avatar(u, true)}<div class="amigo-info"><strong>${esc(u.username)}</strong></div>${boton(u)}</li>`).join('')
                : '<li class="vacio">Sin resultados.</li>';
        }, 300);
    }

    // --------------------------------------------------------------- eventos
    async function alFiltrar(cambio) {
        Object.assign(
            estado.filtro,
            { scope: 'todas', grupo: null, juego: null },
            cambio
        );

        await cargarNoticias(true);
    }

    const acciones = {
        inicio: (_, ev) => {
            ev.preventDefault();
            history.replaceState(null, '', '/');
            return alFiltrar({});
        },

        salir: () => cerrarSesion(),

        'abrir-perfil': () => abrirPerfil(),
        'cerrar-perfil': () => cerrarPerfil(),

        filtro: (b) => alFiltrar({ scope: b.dataset.scope }),

        'filtro-grupo': (b) => alFiltrar({
            grupo: estado.filtro.grupo === Number(b.dataset.id)
                ? null
                : Number(b.dataset.id)
        }),

        'filtro-tema': (b) => alFiltrar({
            juego: estado.filtro.juego === Number(b.dataset.id)
                ? null
                : Number(b.dataset.id)
        }),

        'quitar-filtro': () => alFiltrar({}),

        mas: () => cargarNoticias(false),

        'unirse-grupo': async (b) => {
            await api(`/grupos/${b.dataset.id}/unirse/`, { method: 'POST' });
            await cargarGrupos();
            aviso('Te has unido al grupo');
        },

        'salir-grupo': async (b) => {
            await api(`/grupos/${b.dataset.id}/salir/`, { method: 'POST' });

            if (estado.filtro.grupo === Number(b.dataset.id)) {
                await alFiltrar({});
            }

            await cargarGrupos();
        },

        reaccion: reaccionar,
        comentarios: alternarComentarios,
        'borrar-noticia': borrarNoticia,

        responder: async (b) => {
            await api(`/amigos/solicitudes/${b.dataset.id}/`, {
                method: 'POST',
                body: { accion: b.dataset.accion }
            });

            await cargarAmigos();
        },

        anadir: async (b) => {
            await api('/amigos/solicitar/', {
                method: 'POST',
                body: { usuario_id: Number(b.dataset.id) }
            });

            aviso('Solicitud enviada');

            buscarUsuarios();
            cargarAmigos();
        },
    };

    document.addEventListener('click', async (ev) => {
        const b = ev.target.closest('[data-action]');

        if (!b || !acciones[b.dataset.action]) return;

        try {
            await acciones[b.dataset.action](b, ev);
        } catch (e) {
            if (e.status !== 401) {
                aviso(e.message, true);
            }
        }
    });

    document.addEventListener('submit', async (ev) => {
        const f = ev.target;

        try {
            if (f.id === 'form-login') {
                await enviarAuth(ev, '/auth/login/', {
                    usuario: f.elements.usuario.value,
                    password: f.elements.password.value
                });
            } else if (f.id === 'form-registro') {
                const e = f.elements;

                await enviarAuth(ev, '/auth/registro/', {
                    username: e.username.value,
                    email: e.email.value,
                    password: e.password.value,
                    password2: e.password2.value
                });
            } else if (f.id === 'form-noticia') {
                await publicarNoticia(ev);
            } else if (f.dataset.form === 'comentario') {
                await enviarComentario(ev);
            } else if (f.id === 'form-perfil') {
                await guardarPerfil(ev);
            } else if (f.id === 'form-password') {
                await guardarPassword(ev);
            } else if (f.id === 'form-grupo') {
                ev.preventDefault();

                const nombre = f.elements.nombre.value.trim();

                if (!nombre) return;

                await api('/grupos/', {
                    method: 'POST',
                    body: { nombre }
                });

                f.reset();

                await cargarGrupos();

                aviso('Grupo creado');
            }
        } catch (e) {
            if (e.status !== 401) {
                aviso(e.message, true);
            }
        }
    });

    document.addEventListener('click', (ev) => {
        const t = ev.target.closest('.tab');

        if (t) {
            cambiarTab(t.dataset.tab);
        }
    });

    $('#buscar-usuarios').addEventListener('input', () => buscarUsuarios());

    // Previsualización del avatar mientras se edita.
    $('#form-perfil').addEventListener('input', (ev) => {
        if (ev.target.name === 'username' || ev.target.name === 'foto') {
            pintarAvatarPerfil();
        }
    });

    // Cerrar el perfil al pulsar fuera de la ventana.
    $('#modal-perfil').addEventListener('click', (ev) => {
        if (ev.target.id === 'modal-perfil') {
            cerrarPerfil();
        }
    });

    // Cerrar el perfil con Escape.
    document.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape' && !$('#modal-perfil').hidden) {
            cerrarPerfil();
        }
    });

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && estado.usuario) {
            cargarAmigos();
        }
    });

    // Si la imagen de una noticia no carga, se quita en vez de dejar un hueco roto.
    document.addEventListener('error', (ev) => {
        if (ev.target.classList?.contains('noticia-img')) {
            ev.target.remove();
        }
    }, true);

    arrancar();
})();
