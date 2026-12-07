/* ============================================
   Homero IA - Widget del asistente local
   ============================================ */

(function () {
    'use strict';

    var widget = document.getElementById('ia-widget');
    if (!widget) {
        return;
    }

    var toggle = document.getElementById('ia-toggle');
    var closeBtn = document.getElementById('ia-close');
    var panel = document.getElementById('ia-panel');
    var form = document.getElementById('ia-form');
    var input = document.getElementById('ia-input');
    var sendBtn = document.getElementById('ia-send');
    var messages = document.getElementById('ia-messages');
    var suggestionsBox = document.getElementById('ia-suggestions');
    var badge = document.getElementById('ia-alert-badge');
    var historyBtn = document.getElementById('ia-history');
    var historyPanel = document.getElementById('ia-history-panel');
    var historyList = document.getElementById('ia-history-list');
    var historyClose = document.getElementById('ia-history-close');
    var newBtn = document.getElementById('ia-new');
    var micBtn = document.getElementById('ia-mic');
    var estadoEl = document.getElementById('ia-estado');
    var chatUrl = widget.getAttribute('data-chat-url');
    var historialUrl = widget.getAttribute('data-historial-url');
    var limpiarUrl = widget.getAttribute('data-limpiar-url');
    var feedbackUrl = widget.getAttribute('data-feedback-url');
    var conversacionesUrl = widget.getAttribute('data-conversaciones-url');
    var estadoUrl = widget.getAttribute('data-estado-url');
    var alertasUrl = widget.getAttribute('data-alertas-url');
    var csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
    var csrfToken = csrfInput ? csrfInput.value : '';
    var enviando = false;
    var abortador = null;
    var temporizador = null;
    var historialCargado = false;
    var conversacionActual = null;
    var focoAnterior = null;
    var TIEMPO_MAXIMO = 25000;

    /* Modal de eliminación de conversación */
    var modalEliminar = document.getElementById('ia-modal-eliminar');
    var modalFondo = document.getElementById('ia-modal-eliminar') && document.querySelector('#ia-modal-eliminar .ia-modal-fondo');
    var modalCerrar = document.getElementById('ia-modal-eliminar-cerrar');
    var modalCancelar = document.getElementById('ia-modal-eliminar-cancelar');
    var modalConfirmar = document.getElementById('ia-modal-eliminar-confirmar');
    var modalResolver = null;

    var SUGERENCIAS_INICIALES = [
        '¿Qué productos tienen bajo stock?',
        'Comparativa mes actual vs anterior',
        '¿Cuál es mi utilidad este mes?',
        'Mejor cliente',
        '¿Qué no le puedo dar a mi perro?'
    ];

    function escapar(texto) {
        return String(texto == null ? '' : texto)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    /* Los emojis de las respuestas se sustituyen por iconos profesionales. */
    var EMOJI_ICONOS = {
        '📊': 'chart-bar', '📈': 'chart-line', '📉': 'chart-line-down',
        '📦': 'box', '📋': 'clipboard-list', '🗂️': 'folder-open',
        '🗂': 'folder-open', '📝': 'file-lines', '📄': 'file-lines',
        '✅': 'circle-check', '❌': 'circle-xmark', '⚠️': 'triangle-exclamation',
        '⚠': 'triangle-exclamation', '🚫': 'ban', '🔒': 'lock', '🔔': 'bell',
        '💡': 'lightbulb', '🎯': 'bullseye', '📌': 'thumbtack', '⭐': 'star',
        '💰': 'sack-dollar', '💳': 'credit-card', '🧾': 'receipt',
        '🏆': 'trophy', '🏅': 'medal', '📣': 'bullhorn',
        '👥': 'users', '👤': 'user', '🙋': 'user', '🧍': 'user',
        '🐾': 'paw', '🐕': 'dog', '🐩': 'dog', '🐱': 'cat', '🐈': 'cat',
        '🛁': 'bath', '💊': 'capsules', '🏠': 'house', '🎾': 'baseball',
        '🛒': 'cart-shopping', '🚚': 'truck', '🧹': 'broom',
        '👋': 'hand-wave', '👍': 'thumbs-up', '👎': 'thumbs-down',
        '✍️': 'pen', '✍': 'pen', '🔍': 'magnifying-glass',
        '🐌': 'snail', '💤': 'moon', '🤝': 'handshake', '🚀': 'rocket',
        '⚙️': 'gear', '⚙': 'gear', '🛍️': 'bag-shopping', '📆': 'calendar-days',
        '📅': 'calendar-days', '💬': 'comment-dots', '🕒': 'clock',
        '🔄': 'rotate', '🎁': 'gift', '🧮': 'calculator',
        '⏳': 'hourglass-half', '⏰': 'clock',
        '🏷️': 'tag', '🏷': 'tag', '↩️': 'rotate-left', '↩': 'rotate-left'
    };

    function iconosEmoji(texto) {
        Object.keys(EMOJI_ICONOS)
            .sort(function (a, b) { return b.length - a.length; })
            .forEach(function (emoji) {
            var icono = '<span class="ia-emoji-icon" aria-hidden="true"><i class="fa-solid fa-' +
                EMOJI_ICONOS[emoji] + '"></i></span>';
            texto = texto.split(emoji).join(icono);
        });
        // Red de seguridad: cualquier emoji no mapeado se elimina.
        try {
            texto = texto.replace(/\p{Extended_Pictographic}\uFE0F?/gu, '');
        } catch (e) {
            texto = texto.replace(
                /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}]/gu,
                ''
            );
        }
        return texto;
    }

    function formatear(texto) {
        var seguro = iconosEmoji(escapar(texto));
        seguro = seguro.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
        seguro = seguro.replace(
            /(https?:\/\/[^\s<]+)/g,
            '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>'
        );
        seguro = seguro.replace(/^\s*[-–]\s+/gm, '<span class="ia-bullet">•</span> ');
        return seguro.replace(/\n/g, '<br>');
    }

    function bajarScroll() {
        messages.scrollTop = messages.scrollHeight;
    }

    function agregarTabla(burbuja, tabla) {
        if (!tabla || !tabla.columnas || !tabla.filas) {
            return;
        }

        if (tabla.titulo) {
            var titulo = document.createElement('div');
            titulo.className = 'ia-table-title';
            titulo.innerHTML = formatear(tabla.titulo);
            burbuja.appendChild(titulo);
        }

        var contenedor = document.createElement('div');
        contenedor.className = 'ia-table-wrap';

        var table = document.createElement('table');
        table.className = 'ia-table';

        var thead = document.createElement('thead');
        var filaCabecera = document.createElement('tr');
        tabla.columnas.forEach(function (columna) {
            var th = document.createElement('th');
            th.textContent = columna;
            filaCabecera.appendChild(th);
        });
        thead.appendChild(filaCabecera);
        table.appendChild(thead);

        var tbody = document.createElement('tbody');
        tabla.filas.forEach(function (fila) {
            var tr = document.createElement('tr');
            fila.forEach(function (valor) {
                var td = document.createElement('td');
                td.textContent = valor == null ? '' : valor;
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        contenedor.appendChild(table);
        burbuja.appendChild(contenedor);

        if (tabla.total) {
            var total = document.createElement('div');
            total.className = 'ia-table-total';
            total.innerHTML = '<span>Total</span><span>' + escapar(tabla.total) + '</span>';
            burbuja.appendChild(total);
        }
    }

    function agregarGrafica(burbuja, grafica) {
        if (!grafica || !grafica.valores || !grafica.valores.length) {
            return;
        }

        var etiquetas = grafica.etiquetas || [];
        var valores = grafica.valores.map(function (valor) {
            var numero = Number(valor);
            return isNaN(numero) ? 0 : numero;
        });
        var maximo = Math.max.apply(null, valores.concat([1]));

        var contenedor = document.createElement('div');
        contenedor.className = 'ia-chart';
        contenedor.setAttribute('role', 'img');
        contenedor.setAttribute('aria-label', grafica.titulo || 'Gráfica de datos');

        valores.forEach(function (valor, indice) {
            var item = document.createElement('div');
            item.className = 'ia-chart-item';
            item.title = (etiquetas[indice] || '') + ': ' + valor;

            var valorTexto = document.createElement('span');
            valorTexto.className = 'ia-chart-value';
            valorTexto.textContent = valor;

            var barra = document.createElement('div');
            barra.className = 'ia-chart-bar';
            barra.style.height = Math.max((valor / maximo) * 100, 3) + '%';

            var etiqueta = document.createElement('span');
            etiqueta.className = 'ia-chart-label';
            etiqueta.textContent = etiquetas[indice] || '';

            item.appendChild(valorTexto);
            item.appendChild(barra);
            item.appendChild(etiqueta);
            contenedor.appendChild(item);
        });

        burbuja.appendChild(contenedor);
    }

    function agregarFeedback(burbuja, mensajeId, valorActual) {
        if (!feedbackUrl || !mensajeId) {
            return;
        }

        var barra = document.createElement('div');
        barra.className = 'ia-feedback';

        [
            [1, '<i class="fa-solid fa-thumbs-up"></i>'],
            [-1, '<i class="fa-solid fa-thumbs-down"></i>']
        ].forEach(function (opcion) {
            var boton = document.createElement('button');
            boton.type = 'button';
            boton.className = 'ia-feedback-btn' +
                (Number(valorActual) === opcion[0] ? ' activo' : '');
            boton.innerHTML = opcion[1];
            boton.title = opcion[0] === 1
                ? 'Respuesta útil' : 'Respuesta no útil';
            boton.setAttribute('aria-label', boton.title);
            boton.addEventListener('click', function () {
                if (boton.classList.contains('activo')) {
                    return;
                }
                fetch(feedbackUrl, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfToken
                    },
                    credentials: 'same-origin',
                    body: JSON.stringify({
                        mensaje_id: mensajeId,
                        feedback: opcion[0]
                    })
                })
                    .then(function (respuesta) { return respuesta.json(); })
                    .then(function (datos) {
                        if (!datos.ok) {
                            return;
                        }
                        Array.prototype.forEach.call(
                            barra.querySelectorAll('.ia-feedback-btn'),
                            function (otro) { otro.classList.remove('activo'); }
                        );
                        boton.classList.add('activo');
                    })
                    .catch(function () {});
            });
            barra.appendChild(boton);
        });

        burbuja.appendChild(barra);
    }

    function agregarCopiar(burbuja, texto) {
        if (!navigator.clipboard) {
            return;
        }
        var barra = document.createElement('div');
        barra.className = 'ia-actions';

        var boton = document.createElement('button');
        boton.type = 'button';
        boton.className = 'ia-feedback-btn';
        boton.title = 'Copiar respuesta';
        boton.setAttribute('aria-label', 'Copiar respuesta');
        boton.innerHTML = '<i class="fa-solid fa-copy"></i>';

        boton.addEventListener('click', function () {
            navigator.clipboard.writeText(String(texto || '')).then(function () {
                boton.innerHTML = '<i class="fa-solid fa-check"></i>';
                boton.title = 'Copiado';
                window.setTimeout(function () {
                    boton.innerHTML = '<i class="fa-solid fa-copy"></i>';
                    boton.title = 'Copiar respuesta';
                }, 1600);
            }).catch(function () {});
        });

        barra.appendChild(boton);
        burbuja.appendChild(barra);
    }

    function agregarMensaje(texto, rol, extra) {
        var contenedor = document.createElement('div');
        contenedor.className = 'ia-msg ' + (rol === 'usuario' ? 'ia-msg-usuario' : 'ia-msg-ia');

        var burbuja = document.createElement('div');
        burbuja.className = 'ia-bubble';
        burbuja.innerHTML = formatear(texto);

        if (rol !== 'usuario' && extra) {
            agregarTabla(burbuja, extra.tabla);
            agregarGrafica(burbuja, extra.grafica);
            agregarCopiar(burbuja, texto);
            agregarFeedback(burbuja, extra.mensaje_id, extra.feedback);
        }

        contenedor.appendChild(burbuja);
        messages.appendChild(contenedor);
        bajarScroll();

        return contenedor;
    }

    function mostrarEscribiendo() {
        var contenedor = document.createElement('div');
        contenedor.className = 'ia-msg ia-msg-ia ia-typing';
        contenedor.innerHTML = '<div class="ia-bubble"><span></span><span></span><span></span></div>';
        messages.appendChild(contenedor);
        bajarScroll();
        return contenedor;
    }

    function mostrarSugerencias(lista) {
        suggestionsBox.innerHTML = '';

        (lista || []).forEach(function (texto) {
            var chip = document.createElement('button');
            chip.type = 'button';
            chip.className = 'ia-chip';
            chip.textContent = texto;

            chip.addEventListener('click', function () {
                if (/\s$/.test(texto)) {
                    input.value = texto;
                    input.focus();
                    ajustarAltura();
                } else {
                    enviar(texto);
                }
            });

            suggestionsBox.appendChild(chip);
        });
    }

    function ajustarAltura() {
        input.style.height = 'auto';
        input.style.height = Math.min(input.scrollHeight, 110) + 'px';
    }

    function abrir() {
        focoAnterior = document.activeElement;
        widget.classList.add('abierto');
        toggle.setAttribute('aria-expanded', 'true');
        if (!suggestionsBox.children.length) {
            mostrarSugerencias(SUGERENCIAS_INICIALES);
        }
        window.setTimeout(function () {
            input.focus();
            bajarScroll();
        }, 60);
    }

    function cerrar() {
        widget.classList.remove('abierto');
        toggle.setAttribute('aria-expanded', 'false');
        ocultarConversaciones();
        if (focoAnterior && typeof focoAnterior.focus === 'function') {
            focoAnterior.focus();
        } else {
            toggle.focus();
        }
    }

    function alternarEnvio(activo) {
        enviando = activo;
        sendBtn.innerHTML = activo
            ? '<i class="fa-solid fa-stop"></i>'
            : '<i class="fa-solid fa-paper-plane"></i>';
        sendBtn.setAttribute(
            'aria-label',
            activo ? 'Detener respuesta' : 'Enviar mensaje'
        );
        sendBtn.title = activo ? 'Detener respuesta' : 'Enviar mensaje';
    }

    function detener() {
        if (abortador) {
            abortador.abort();
        }
        if (temporizador) {
            window.clearTimeout(temporizador);
            temporizador = null;
        }
    }

    function enviar(texto) {
        var mensaje = (texto || '').trim();
        if (!mensaje || enviando) {
            return;
        }

        alternarEnvio(true);
        mostrarSugerencias([]);
        agregarMensaje(mensaje, 'usuario');

        input.value = '';
        ajustarAltura();

        var escribiendo = mostrarEscribiendo();

        abortador = new AbortController();
        temporizador = window.setTimeout(detener, TIEMPO_MAXIMO);

        fetch(chatUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken
            },
            credentials: 'same-origin',
            signal: abortador.signal,
            body: JSON.stringify({ mensaje: mensaje })
        })
            .then(function (respuesta) {
                return respuesta.json().catch(function () {
                    return {
                        ok: false,
                        respuesta: 'El servidor devolvió una respuesta no válida.'
                    };
                });
            })
            .then(function (datos) {
                escribiendo.remove();
                agregarMensaje(
                    datos.respuesta || 'No pude procesar la solicitud.',
                    'ia',
                    {
                        tabla: datos.tabla,
                        grafica: datos.grafica,
                        mensaje_id: datos.mensaje_id
                    }
                );
                mostrarSugerencias(datos.sugerencias || []);
                cargarAlertas();
            })
            .catch(function (error) {
                escribiendo.remove();
                if (error && error.name === 'AbortError') {
                    agregarMensaje(
                        'Respuesta detenida. Puedes reformular la pregunta o intentarlo de nuevo.',
                        'ia'
                    );
                } else {
                    agregarMensaje(
                        'No pude conectar con el asistente. Verifica que el servidor esté en ejecución e intenta de nuevo.',
                        'ia'
                    );
                }
                mostrarSugerencias(SUGERENCIAS_INICIALES);
            })
            .finally(function () {
                if (temporizador) {
                    window.clearTimeout(temporizador);
                    temporizador = null;
                }
                abortador = null;
                alternarEnvio(false);
                input.focus();
            });
    }

    function cargarHistorial(forzar) {
        if (historialCargado && !forzar) {
            return;
        }
        historialCargado = true;

        if (!historialUrl) {
            return;
        }

        fetch(historialUrl, { credentials: 'same-origin' })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                if (!datos.ok || !datos.historial || !datos.historial.length) {
                    if (forzar) {
                        agregarMensaje(
                            'Todavía no hay mensajes guardados en esta conversación.',
                            'ia'
                        );
                    }
                    return;
                }

                renderMensajes(datos.historial);
            })
            .catch(function () {
                if (forzar) {
                    agregarMensaje('No pude cargar el historial.', 'ia');
                }
            });
    }

    function reiniciarMensajes() {
        Array.prototype.slice.call(
            messages.querySelectorAll('.ia-msg')
        ).slice(1).forEach(function (nodo) { nodo.remove(); });
    }

    function fechaCorta(iso) {
        if (!iso) {
            return '';
        }
        var fecha = new Date(iso);
        if (isNaN(fecha.getTime())) {
            return '';
        }
        var hoy = new Date();
        var mismoDia = fecha.toDateString() === hoy.toDateString();
        try {
            return mismoDia
                ? fecha.toLocaleTimeString('es-CO', {
                    hour: '2-digit', minute: '2-digit'
                })
                : fecha.toLocaleDateString('es-CO', {
                    day: '2-digit', month: 'short'
                });
        } catch (error) {
            return fecha.toLocaleDateString();
        }
    }

    function renderMensajes(lista) {
        var live = messages.getAttribute('aria-live');
        messages.setAttribute('aria-live', 'off');
        reiniciarMensajes();

        (lista || []).forEach(function (entrada) {
            agregarMensaje(
                entrada.texto || entrada.mensaje || '',
                entrada.rol === 'usuario' ? 'usuario' : 'ia',
                {
                    mensaje_id: entrada.id,
                    feedback: entrada.feedback
                }
            );
        });

        messages.setAttribute('aria-live', live || 'polite');
        if (!lista || !lista.length) {
            agregarMensaje('Esta conversación todavía no tiene mensajes.', 'ia');
        }
        bajarScroll();
    }

    function mostrarConversaciones() {
        if (!historyPanel) {
            return;
        }
        historyPanel.hidden = false;
        cargarConversaciones();
    }

    function ocultarConversaciones() {
        if (historyPanel) {
            historyPanel.hidden = true;
        }
    }

    function cargarConversaciones() {
        if (!conversacionesUrl || !historyList) {
            return;
        }

        historyList.innerHTML = '<div class="ia-drawer-empty">Cargando...</div>';

        fetch(conversacionesUrl, { credentials: 'same-origin' })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                historyList.innerHTML = '';
                if (!datos.ok || !datos.conversaciones || !datos.conversaciones.length) {
                    historyList.innerHTML =
                        '<div class="ia-drawer-empty">Aún no hay conversaciones guardadas.</div>';
                    return;
                }

                datos.conversaciones.forEach(function (conv) {
                    var item = document.createElement('div');
                    item.className = 'ia-conv';
                    item.setAttribute('data-id', conv.id);

                    var abrirBtn = document.createElement('button');
                    abrirBtn.type = 'button';
                    abrirBtn.className = 'ia-conv-open';
                    if (conversacionActual === conv.id) {
                        abrirBtn.classList.add('activa');
                    }

                    var titulo = document.createElement('span');
                    titulo.className = 'ia-conv-title';
                    titulo.textContent = conv.titulo || 'Nueva conversación';

                    var fecha = document.createElement('span');
                    fecha.className = 'ia-conv-date';
                    fecha.textContent = fechaCorta(conv.updated_at);

                    abrirBtn.appendChild(titulo);
                    abrirBtn.appendChild(fecha);
                    abrirBtn.addEventListener('click', function () {
                        abrirConversacion(conv.id);
                    });

                    var borrarBtn = document.createElement('button');
                    borrarBtn.type = 'button';
                    borrarBtn.className = 'ia-conv-delete';
                    borrarBtn.title = 'Eliminar conversación';
                    borrarBtn.setAttribute('aria-label', 'Eliminar conversación');
                    borrarBtn.innerHTML = '<i class="fa-solid fa-trash"></i>';
                    borrarBtn.addEventListener('click', function (evento) {
                        evento.stopPropagation();
                        eliminarConversacion(conv.id);
                    });

                    item.appendChild(abrirBtn);
                    item.appendChild(borrarBtn);
                    historyList.appendChild(item);
                });
            })
            .catch(function () {
                historyList.innerHTML =
                    '<div class="ia-drawer-empty">No pude cargar las conversaciones.</div>';
            });
    }

    function abrirConversacion(id) {
        fetch(conversacionesUrl + id + '/abrir/', {
            method: 'POST',
            headers: { 'X-CSRFToken': csrfToken },
            credentials: 'same-origin'
        })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                if (!datos.ok) {
                    throw new Error('No se pudo abrir');
                }
                return fetch(conversacionesUrl + id + '/', {
                    credentials: 'same-origin'
                });
            })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                if (!datos.ok) {
                    throw new Error('No se pudo leer');
                }
                conversacionActual = id;
                historialCargado = true;
                renderMensajes(datos.mensajes);
                mostrarSugerencias([]);
                ocultarConversaciones();
                input.focus();
            })
            .catch(function () {
                agregarMensaje('No pude abrir esa conversación.', 'ia');
            });
    }

    function eliminarConversacion(id) {
        var titulo = '';
        var item = document.querySelector('#ia-history-list .ia-conv[data-id="' + id + '"]');
        if (item) {
            var t = item.querySelector('.ia-conv-title');
            titulo = t ? t.textContent : '';
        }

        abrirModalEliminar(titulo).then(function (confirmado) {
            if (!confirmado) {
                return;
            }

            fetch(conversacionesUrl + id + '/eliminar/', {
                method: 'POST',
                headers: { 'X-CSRFToken': csrfToken },
                credentials: 'same-origin'
            })
                .then(function (respuesta) { return respuesta.json(); })
                .then(function (datos) {
                    if (!datos.ok) {
                        throw new Error('No se pudo eliminar');
                    }
                    if (conversacionActual === id) {
                        conversacionActual = null;
                        reiniciarMensajes();
                        mostrarSugerencias(SUGERENCIAS_INICIALES);
                    }
                    cargarConversaciones();
                })
                .catch(function () {
                    agregarMensaje('No pude eliminar la conversación.', 'ia');
                });
        });
    }

    function abrirModalEliminar(tituloConversacion) {
        return new Promise(function (resolve) {
            if (!modalEliminar) {
                resolve(false);
                return;
            }

            var texto = document.getElementById('ia-modal-eliminar-texto');
            if (texto && tituloConversacion) {
                texto.textContent = '¿Eliminar la conversación "' + escapar(tituloConversacion) + '" y todos sus mensajes? Esta acción no se puede deshacer.';
            } else if (texto) {
                texto.textContent = '¿Eliminar esta conversación y todos sus mensajes? Esta acción no se puede deshacer.';
            }

            modalResolver = resolve;

            function cerrar() {
                cerrarModalEliminar();
            }

            function confirmar() {
                cerrarModalEliminar();
                if (modalResolver) {
                    modalResolver(true);
                    modalResolver = null;
                }
            }

            function cancelar() {
                cerrarModalEliminar();
                if (modalResolver) {
                    modalResolver(false);
                    modalResolver = null;
                }
            }

            function tecla(evento) {
                if (evento.key === 'Escape') {
                    cancelar();
                }
                if (evento.key === 'Enter') {
                    confirmar();
                }
            }

            modalCerrar.addEventListener('click', cancelar, { once: true });
            modalCancelar.addEventListener('click', cancelar, { once: true });
            modalConfirmar.addEventListener('click', confirmar, { once: true });
            modalFondo.addEventListener('click', cancelar, { once: true });
            document.addEventListener('keydown', tecla, { once: true });

            modalEliminar.hidden = false;
            modalConfirmar.focus();
        });
    }

    function cerrarModalEliminar() {
        if (!modalEliminar) {
            return;
        }
        modalEliminar.hidden = true;
    }

    function nuevaConversacion() {
        if (!limpiarUrl) {
            return;
        }

        var hayMensajes = messages.querySelectorAll('.ia-msg').length > 1;
        if (hayMensajes && !window.confirm(
            '¿Iniciar una nueva conversación? La actual quedará guardada en el historial.'
        )) {
            return;
        }

        fetch(limpiarUrl, {
            method: 'POST',
            headers: { 'X-CSRFToken': csrfToken },
            credentials: 'same-origin'
        })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function () {
                conversacionActual = null;
                reiniciarMensajes();
                mostrarSugerencias(SUGERENCIAS_INICIALES);
                ocultarConversaciones();
                input.focus();
            })
            .catch(function () {
                agregarMensaje('No pude iniciar una conversación nueva.', 'ia');
            });
    }

    function cargarEstado() {
        if (!estadoUrl || !estadoEl) {
            return;
        }

        fetch(estadoUrl, { credentials: 'same-origin' })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                estadoEl.className = 'ia-estado-' + (datos.estado || 'reglas');
                estadoEl.innerHTML =
                    '<i class="fa-solid fa-circle ia-status-dot"></i>';
                estadoEl.appendChild(document.createTextNode(
                    datos.etiqueta || 'Solo reglas locales'
                ));
                estadoEl.title = datos.modelo
                    ? 'Modelo: ' + datos.modelo
                    : 'Reglas locales de Django';
            })
            .catch(function () {
                estadoEl.className = 'ia-estado-sin_modelo';
                estadoEl.innerHTML =
                    '<i class="fa-solid fa-circle ia-status-dot"></i>';
                estadoEl.appendChild(document.createTextNode('Solo reglas locales'));
            });
    }

    function cargarAlertas() {
        if (!alertasUrl || !badge) {
            return;
        }

        fetch(alertasUrl, { credentials: 'same-origin' })
            .then(function (respuesta) { return respuesta.json(); })
            .then(function (datos) {
                var total = Number(datos.stock_bajo || 0);
                if (total > 0) {
                    badge.hidden = false;
                    badge.textContent = total > 99 ? '99+' : String(total);
                    badge.title = total + ' producto(s) con stock bajo';
                } else {
                    badge.hidden = true;
                }
            })
            .catch(function () { /* silencioso */ });
    }

    if (historyBtn) {
        historyBtn.addEventListener('click', function () {
            if (historyPanel && !historyPanel.hidden) {
                ocultarConversaciones();
            } else {
                mostrarConversaciones();
            }
        });
    }

    if (historyClose) {
        historyClose.addEventListener('click', function () {
            ocultarConversaciones();
            historyBtn.focus();
        });
    }

    if (newBtn) {
        newBtn.addEventListener('click', nuevaConversacion);
    }

    /* ---- Voz (Web Speech API; en algunos navegadores usa servicios externos) ---- */
    var Reconocimiento = window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!Reconocimiento && micBtn) {
        micBtn.hidden = true;
    } else if (micBtn) {
        var reconocimiento = new Reconocimiento();
        reconocimiento.lang = 'es-CO';
        reconocimiento.interimResults = false;
        reconocimiento.continuous = false;
        reconocimiento.maxAlternatives = 1;
        var escuchando = false;

        reconocimiento.onstart = function () {
            escuchando = true;
            micBtn.classList.add('escuchando');
            micBtn.setAttribute('aria-label', 'Escuchando...');
        };

        reconocimiento.onresult = function (evento) {
            var transcripcion = evento.results[0][0].transcript;
            if (transcripcion) {
                enviar(transcripcion);
            }
        };

        reconocimiento.onerror = function () {
            agregarMensaje(
                'No pude escucharte. Revisa el micrófono o escribe el mensaje.',
                'ia'
            );
        };

        reconocimiento.onend = function () {
            escuchando = false;
            micBtn.classList.remove('escuchando');
            micBtn.setAttribute('aria-label', 'Dictar por voz');
        };

        micBtn.addEventListener('click', function () {
            if (escuchando) {
                reconocimiento.stop();
                return;
            }
            try {
                reconocimiento.start();
            } catch (error) {
                reconocimiento.stop();
            }
        });
    }

    toggle.addEventListener('click', function () {
        if (widget.classList.contains('abierto')) {
            cerrar();
        } else {
            abrir();
        }
    });

    closeBtn.addEventListener('click', cerrar);

    document.addEventListener('keydown', function (evento) {
        if (evento.key === 'Escape' && widget.classList.contains('abierto')) {
            if (historyPanel && !historyPanel.hidden) {
                ocultarConversaciones();
                historyBtn.focus();
            } else {
                cerrar();
            }
            return;
        }

        if (
            evento.key === 'Tab' &&
            widget.classList.contains('abierto') &&
            panel
        ) {
            var enfocables = Array.prototype.filter.call(
                panel.querySelectorAll(
                    'button:not([disabled]), textarea, input, a[href]'
                ),
                function (nodo) {
                    return nodo.offsetParent !== null;
                }
            );
            if (!enfocables.length) {
                return;
            }
            var primero = enfocables[0];
            var ultimo = enfocables[enfocables.length - 1];
            if (evento.shiftKey && document.activeElement === primero) {
                evento.preventDefault();
                ultimo.focus();
            } else if (!evento.shiftKey && document.activeElement === ultimo) {
                evento.preventDefault();
                primero.focus();
            }
        }
    });

    form.addEventListener('submit', function (evento) {
        evento.preventDefault();
        if (enviando) {
            detener();
            return;
        }
        enviar(input.value);
    });

    input.addEventListener('keydown', function (evento) {
        if (evento.key === 'Enter' && !evento.shiftKey) {
            evento.preventDefault();
            if (enviando) {
                detener();
            } else {
                enviar(input.value);
            }
        }
    });

    input.addEventListener('input', ajustarAltura);

    // Botones que abren el asistente desde cualquier parte del sistema.
    document.querySelectorAll('[data-ia-open]').forEach(function (boton) {
        boton.addEventListener('click', function (evento) {
            evento.preventDefault();
            abrir();
        });
    });

    mostrarSugerencias(SUGERENCIAS_INICIALES);
    cargarHistorial(false);
    cargarAlertas();
    cargarEstado();
    window.setInterval(cargarAlertas, 60000);
    window.setInterval(cargarEstado, 120000);

    /* ============================================
       Generador de descripciones en el formulario
       ============================================ */

    var botonDescripcion = document.getElementById('ia-generar-descripcion');

    if (botonDescripcion) {
        var campoNombre = document.getElementById('id_nombre');
        var campoCategoria = document.getElementById('id_categoria');
        var campoPrecio = document.getElementById('id_precio');
        var campoStock = document.getElementById('id_stock');
        var campoDescripcion = document.getElementById('id_descripcion');
        var urlDescripcion = botonDescripcion.getAttribute('data-url');
        var tokenPagina = document.querySelector('input[name="csrfmiddlewaretoken"]');

        botonDescripcion.addEventListener('click', function () {
            var nombre = campoNombre ? campoNombre.value.trim() : '';

            if (!nombre) {
                if (campoNombre) {
                    campoNombre.focus();
                }
                botonDescripcion.innerHTML = '<i class="fa-solid fa-circle-exclamation"></i> Escribe primero el nombre';
                window.setTimeout(function () {
                    botonDescripcion.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles"></i> Generar descripción con IA';
                }, 2200);
                return;
            }

            var categoria = '';
            if (campoCategoria && campoCategoria.value && campoCategoria.options.length) {
                var opcion = campoCategoria.options[campoCategoria.selectedIndex];
                categoria = opcion ? opcion.text : '';
            }

            var contenidoOriginal = botonDescripcion.innerHTML;
            botonDescripcion.disabled = true;
            botonDescripcion.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Generando...';

            fetch(urlDescripcion, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': tokenPagina ? tokenPagina.value : csrfToken
                },
                credentials: 'same-origin',
                body: JSON.stringify({
                    nombre: nombre,
                    categoria: categoria,
                    precio: campoPrecio ? campoPrecio.value : '',
                    stock: campoStock ? campoStock.value : ''
                })
            })
                .then(function (respuesta) {
                    return respuesta.json();
                })
                .then(function (datos) {
                    if (datos.ok && datos.descripcion && campoDescripcion) {
                        campoDescripcion.value = datos.descripcion;
                        campoDescripcion.focus();
                        botonDescripcion.innerHTML = '<i class="fa-solid fa-circle-check"></i> Descripción generada';
                    } else {
                        botonDescripcion.innerHTML = '<i class="fa-solid fa-circle-exclamation"></i> No se pudo generar';
                    }
                })
                .catch(function () {
                    botonDescripcion.innerHTML = '<i class="fa-solid fa-circle-exclamation"></i> Error de conexión';
                })
                .finally(function () {
                    window.setTimeout(function () {
                        botonDescripcion.disabled = false;
                        botonDescripcion.innerHTML = contenidoOriginal;
                    }, 1800);
                });
        });
    }
})();
