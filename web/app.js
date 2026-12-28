// Audio a Texto · lógica del navegador
(function () {
  'use strict';

  const $ = id => document.getElementById(id);
  const PANELES = ['panelSubir', 'panelProgreso', 'panelError', 'panelResultado'];
  const EXT_OK = ['.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v', '.mpg', '.mpeg', '.ts', '.3gp',
    '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.opus', '.wma'];
  const IDIOMAS = { es: 'Español', en: 'Inglés', fr: 'Francés', pt: 'Portugués', it: 'Italiano', de: 'Alemán' };

  let archivo = null, jid = null, tInicio = 0, relojTimer = null, sondeoTimer = null, copiaTimer = null;

  const zona = $('zona'), input = $('archivo'), ficha = $('ficha'), opciones = $('opciones'), btnProcesar = $('btnProcesar');
  const barra = $('barraRelleno'), pMensaje = $('pMensaje'), pReloj = $('pReloj'), pNombre = $('pNombre');
  const pasos = { subir: $('pasoSubir'), audio: $('pasoAudio'), texto: $('pasoTexto') };
  const textarea = $('texto'), audio = $('reproductor');

  function mostrar(panel) {
    PANELES.forEach(p => $(p).classList.toggle('oculto', p !== panel));
  }

  function peso(bytes) {
    if (!bytes && bytes !== 0) return '';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1).replace('.', ',') + ' KB';
    if (bytes < 1073741824) return (bytes / 1048576).toFixed(1).replace('.', ',') + ' MB';
    return (bytes / 1073741824).toFixed(2).replace('.', ',') + ' GB';
  }

  function tiempo(seg) {
    seg = Math.max(0, Math.floor(seg));
    const m = Math.floor(seg / 60), s = seg % 60;
    return m + ':' + String(s).padStart(2, '0');
  }

  // ---------- elegir archivo ----------
  function elegirArchivo(f) {
    if (!f) return;
    const nombre = f.name || 'archivo';
    const punto = nombre.lastIndexOf('.');
    const ext = punto >= 0 ? nombre.slice(punto).toLowerCase() : '';
    if (EXT_OK.indexOf(ext) < 0) {
      mostrarError('Ese tipo de archivo (' + (ext || 'sin extensión') + ') no está admitido. Prueba con MP4, MOV, MKV, WEBM, AVI, MP3, WAV o M4A.');
      return;
    }
    archivo = f;
    $('fNombre').textContent = nombre;
    $('fPeso').textContent = peso(f.size) + ' · ' + (f.type || 'archivo ' + ext.slice(1).toUpperCase());
    ficha.classList.remove('oculto');
    opciones.classList.remove('oculto');
    btnProcesar.disabled = false;
    mostrar('panelSubir');
  }

  function limpiar() {
    archivo = null; jid = null;
    input.value = '';
    ficha.classList.add('oculto');
    opciones.classList.add('oculto');
    btnProcesar.disabled = false;
    detener();
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    textarea.value = '';
    mostrar('panelSubir');
  }

  function mostrarError(msg) {
    detener();
    $('eMensaje').textContent = msg || 'Error desconocido';
    mostrar('panelError');
  }

  function detener() {
    if (relojTimer) { clearInterval(relojTimer); relojTimer = null; }
    if (sondeoTimer) { clearTimeout(sondeoTimer); sondeoTimer = null; }
  }

  // ---------- progreso ----------
  function pintarPasos(estado) {
    const orden = ['subir', 'audio', 'texto'];
    const activo = { subiendo: 'subir', audio: 'audio', texto: 'texto', hecho: null }[estado];
    const idx = activo ? orden.indexOf(activo) : 99;
    orden.forEach((k, i) => {
      pasos[k].classList.toggle('hecho', estado === 'hecho' || i < idx);
      pasos[k].classList.toggle('activo', k === activo);
    });
  }

  function ponBarra(p, mensaje) {
    barra.style.width = Math.max(0, Math.min(100, p * 100)).toFixed(1) + '%';
    if (mensaje) pMensaje.textContent = mensaje;
  }

  function arrancarReloj() {
    tInicio = Date.now();
    pReloj.textContent = '0:00';
    if (relojTimer) clearInterval(relojTimer);
    relojTimer = setInterval(() => { pReloj.textContent = tiempo((Date.now() - tInicio) / 1000); }, 500);
  }

  // ---------- procesar ----------
  function procesar() {
    if (!archivo) return;
    btnProcesar.disabled = true;
    jid = null;
    pNombre.textContent = archivo.name;
    pintarPasos('subiendo');
    ponBarra(0, 'Subiendo el archivo…');
    mostrar('panelProgreso');
    arrancarReloj();

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/subir');
    xhr.setRequestHeader('X-Nombre', encodeURIComponent(archivo.name));
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = ev => {
      if (ev.lengthComputable) ponBarra(0.05 * (ev.loaded / ev.total), 'Subiendo el archivo… ' + Math.round(100 * ev.loaded / ev.total) + ' %');
    };
    xhr.onerror = () => mostrarError('No se pudo conectar con la app. ¿Sigue abierta la ventana de servidor.py?');
    xhr.onload = () => {
      let r = null;
      try { r = JSON.parse(xhr.responseText); } catch (e) {}
      if (xhr.status !== 200 || !r || !r.id) {
        mostrarError((r && r.error) || ('Fallo al subir el archivo (código ' + xhr.status + ').'));
        return;
      }
      jid = r.id;
      pintarPasos('audio');
      ponBarra(0.06, 'Extrayendo el audio del vídeo…');
      pedirProcesar();
    };
    xhr.send(archivo);
  }

  function pedirProcesar() {
    const idioma = $('idioma').value || 'auto';
    fetch('/api/procesar', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: jid, idioma: idioma })
    }).then(r => r.json().then(j => ({ ok: r.ok, j: j }))).then(res => {
      if (!res.ok) { mostrarError((res.j && res.j.error) || 'No se pudo empezar a procesar.'); return; }
      sondear();
    }).catch(() => mostrarError('Se perdió la conexión con la app.'));
  }

  function sondear() {
    if (!jid) return;
    fetch('/api/estado?id=' + encodeURIComponent(jid)).then(r => r.json()).then(e => {
      if (!jid) return;
      if (e.estado === 'error') { mostrarError(e.mensaje || 'Error al procesar el archivo.'); return; }
      if (e.estado === 'listo') { terminar(e); return; }
      if (e.estado === 'extrayendo' || e.estado === 'subido') {
        pintarPasos('audio');
        ponBarra(0.07, e.mensaje || 'Extrayendo el audio del vídeo…');
      } else if (e.estado === 'transcribiendo') {
        pintarPasos('texto');
        const p = e.progreso || 0;
        ponBarra(0.08 + 0.9 * p, (e.mensaje || 'Transcribiendo…') + ' ' + Math.round(p * 100) + ' %');
      }
      sondeoTimer = setTimeout(sondear, 650);
    }).catch(() => {
      if (jid) sondeoTimer = setTimeout(sondear, 1500);
    });
  }

  function terminar(e) {
    detener();
    pintarPasos('hecho');
    ponBarra(1, 'Listo');
    pReloj.textContent = tiempo((Date.now() - tInicio) / 1000);
    setTimeout(() => mostrarResultado(e), 300);
  }

  function mostrarResultado(e) {
    textarea.value = e.texto || '';
    const partes = [];
    if (e.idioma_detectado) partes.push('Idioma: ' + (IDIOMAS[e.idioma_detectado] || e.idioma_detectado.toUpperCase()));
    if (e.duracion) partes.push('Duración: ' + tiempo(e.duracion));
    $('resInfo').textContent = partes.join(' · ') || 'Transcripción';
    const q = '?id=' + encodeURIComponent(e.id || jid);
    audio.src = '/api/audio' + q;
    $('dlTxt').href = '/api/descargar' + q + '&formato=txt';
    $('dlSrt').href = '/api/descargar' + q + '&formato=srt';
    $('dlMp3').href = '/api/descargar' + q + '&formato=mp3';
    const base = ((e.nombre || 'transcripcion').replace(/\.[^.]+$/, '') || 'transcripcion').replace(/[\\/:*?"<>|]+/g, '_');
    $('dlTxt').setAttribute('download', base + '.txt');
    $('dlSrt').setAttribute('download', base + '.srt');
    $('dlMp3').setAttribute('download', base + '.mp3');
    contar();
    mostrar('panelResultado');
  }

  function contar() {
    const t = textarea.value.trim();
    const palabras = t ? t.split(/\s+/).length : 0;
    $('resCuenta').textContent = palabras + (palabras === 1 ? ' palabra' : ' palabras') + ' · ' + textarea.value.length + ' caracteres';
  }

  function copiar() {
    const t = textarea.value;
    if (!t) return;
    const listo = () => {
      $('btnCopiar').textContent = '¡Copiado!';
      if (copiaTimer) clearTimeout(copiaTimer);
      copiaTimer = setTimeout(() => { $('btnCopiar').textContent = 'Copiar texto'; }, 1600);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(t).then(listo).catch(() => { textarea.select(); document.execCommand('copy'); listo(); });
    } else {
      textarea.select(); document.execCommand('copy'); listo();
    }
  }

  // ---------- eventos ----------
  zona.addEventListener('click', () => input.click());
  zona.addEventListener('keydown', ev => {
    if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); input.click(); }
  });
  input.addEventListener('change', () => elegirArchivo(input.files && input.files[0]));
  $('quitar').addEventListener('click', limpiar);
  btnProcesar.addEventListener('click', procesar);
  $('btnReintentar').addEventListener('click', limpiar);
  $('btnOtro').addEventListener('click', limpiar);
  $('btnCopiar').addEventListener('click', copiar);
  textarea.addEventListener('input', contar);

  ['dragenter', 'dragover'].forEach(ev => {
    window.addEventListener(ev, e => { e.preventDefault(); if (e.dataTransfer && e.dataTransfer.types && Array.prototype.indexOf.call(e.dataTransfer.types, 'Files') >= 0) zona.classList.add('encima'); });
  });
  ['dragleave', 'dragend'].forEach(ev => window.addEventListener(ev, () => zona.classList.remove('encima')));
  window.addEventListener('dragover', e => e.preventDefault());
  window.addEventListener('drop', e => {
    e.preventDefault();
    zona.classList.remove('encima');
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (!f) return;
    if (!$('panelProgreso').classList.contains('oculto')) return; // no pisar un trabajo en curso
    elegirArchivo(f);
  });
})();
