/* ============================================
   Homero Pet Shop · Interacción del layout v4
   ============================================ */

(function () {
    'use strict';

    var menuBtn = document.getElementById('menu-btn');
    var closeBtn = document.getElementById('sidebar-close');
    var scrim = document.getElementById('sidebar-scrim');
    var collapseKey = 'homero-sidebar-collapsed';

    function guardarPreferencia(colapsada) {
        try {
            window.localStorage.setItem(collapseKey, colapsada ? '1' : '0');
        } catch (error) {
            /* Almacenamiento no disponible: no es crítico. */
        }
    }

    try {
        if (window.localStorage.getItem(collapseKey) === '1') {
            document.body.classList.add('sidebar-collapsed');
        }
    } catch (error) {
        /* Sin preferencia previa. */
    }

    if (!menuBtn) {
        return;
    }

    var desktop = window.matchMedia('(min-width: 901px)');

    function cerrarMovil() {
        document.body.classList.remove('sidebar-open');
    }

    menuBtn.addEventListener('click', function () {
        if (desktop.matches) {
            var colapsada = document.body.classList.toggle('sidebar-collapsed');
            guardarPreferencia(colapsada);
        } else {
            document.body.classList.toggle('sidebar-open');
        }
    });

    if (closeBtn) {
        closeBtn.addEventListener('click', cerrarMovil);
    }

    if (scrim) {
        scrim.addEventListener('click', cerrarMovil);
    }

    document.addEventListener('keydown', function (evento) {
        if (evento.key === 'Escape') {
            cerrarMovil();
        }
    });

    desktop.addEventListener('change', cerrarMovil);

    // Sección activa en la barra superior y en el menú (accesibilidad).
    var activeLabel = document.querySelector('.side-link.active .side-label');
    var sectionLabel = document.getElementById('topbar-section');
    if (activeLabel && sectionLabel) {
        sectionLabel.textContent = activeLabel.textContent.trim();
    }

    var activeLink = document.querySelector('.side-link.active');
    if (activeLink) {
        activeLink.setAttribute('aria-current', 'page');
    }

    // Fecha actual en español.
    var dateNode = document.getElementById('topbar-date');
    if (dateNode) {
        var hoy = new Date();
        var texto = new Intl.DateTimeFormat('es-ES', {
            weekday: 'long', day: 'numeric', month: 'long'
        }).format(hoy);
        dateNode.textContent = texto.charAt(0).toUpperCase() + texto.slice(1);
    }

    // Cierra el menú lateral al navegar en móvil.
    Array.prototype.forEach.call(
        document.querySelectorAll('.side-link'),
        function (link) {
            link.addEventListener('click', function () {
                if (!desktop.matches) {
                    cerrarMovil();
                }
            });
        }
    );
})();

/* ============================================
   Modal genérico de confirmación de eliminación
   ============================================ */

(function () {
    'use strict';

    var modal = document.getElementById('modal-confirm');
    if (!modal) {
        return;
    }

    var titulo = document.getElementById('modal-confirm-titulo');
    var mensaje = document.getElementById('modal-confirm-mensaje');
    var aceptar = document.getElementById('modal-confirm-aceptar');
    var formaPendiente = null;

    function abrir(forma) {
        formaPendiente = forma;
        titulo.textContent = forma.getAttribute('data-confirm-titulo') ||
            'Confirmar eliminación';
        mensaje.textContent = forma.getAttribute('data-confirm') ||
            '¿Deseas continuar?';
        aceptar.textContent = forma.getAttribute('data-confirm-accion') ||
            'Eliminar';
        modal.hidden = false;
        document.body.style.overflow = 'hidden';
        aceptar.focus();
    }

    function cerrar() {
        modal.hidden = true;
        document.body.style.overflow = '';
        formaPendiente = null;
    }

    // Intercepta el envío de formularios marcados con data-confirm.
    document.addEventListener('submit', function (evento) {
        var forma = evento.target;
        if (!forma.matches || !forma.matches('form[data-confirm]')) {
            return;
        }
        if (forma.dataset.confirmado === '1') {
            return;
        }
        evento.preventDefault();
        abrir(forma);
    }, true);

    aceptar.addEventListener('click', function () {
        if (!formaPendiente) {
            return;
        }
        var forma = formaPendiente;
        forma.dataset.confirmado = '1';
        modal.hidden = true;
        document.body.style.overflow = '';
        formaPendiente = null;

        if (typeof forma.requestSubmit === 'function') {
            forma.requestSubmit();
        } else {
            forma.submit();
        }
    });

    Array.prototype.forEach.call(
        modal.querySelectorAll('[data-modal-close]'),
        function (nodo) {
            nodo.addEventListener('click', cerrar);
        }
    );

    document.addEventListener('keydown', function (evento) {
        if (evento.key === 'Escape' && !modal.hidden) {
            cerrar();
        }
    });
})();
