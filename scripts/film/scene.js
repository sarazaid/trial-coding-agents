// Le film VoilaClip : mise en place de la scène et DÉROULÉ.
//
// Aucun minuteur, aucun requestAnimationFrame : chaque mouvement est une animation Web Animations déclarée avec
// ses instants (en secondes depuis le début du film). scripts/film/capturer.py met tout en pause puis fixe
// `currentTime` de chaque animation, image par image. Ouverte telle quelle dans un navigateur, la page joue le
// film une fois (les voyants, eux, tournent en boucle).
//
// Une « piste » = UNE animation par élément et par groupe de propriétés, qui couvre toute la durée : pas
// d'empilement d'animations, donc un état défini à tout instant, dans les deux sens.
(function () {
  'use strict';

  var Q = new URLSearchParams(location.search);
  var FORMAT = Q.get('format') === '9x16' ? '9x16' : '16x9';
  var VERTICAL = FORMAT === '9x16';
  var LANGUE = window.TEXTES[Q.get('lang')] ? Q.get('lang') : 'fr';
  var T = window.TEXTES[LANGUE];

  // ───────── le déroulé (secondes) ─────────
  var DUREE = 22;                       // la boucle entière : l'image de 22 s est l'image de 0 s (fond nu)
  var AFFICHE = 10.9;                   // l'image d'affiche : la régie et ses trois shorts, comme le haut de l'accueil
  var LAPSE = [0.6, 6.0];               // le live défile en accéléré
  var FIN_LIVE = 0.96;                  // position du direct sur la frise à la fin de l'accéléré
  var TEMPS_LIVE = 2 * 3600 + 14 * 60 + 36;   // 02:14:36 au compteur à cet instant
  var PICS = [0.335, 0.61, 0.89];       // les trois temps forts, en fraction de la frise
  var CHAUD = [[0.31, 0.36], [0.58, 0.64], [0.865, 0.915]];
  var SIGNAUX = [1.5, 1.65, 1.8, 1.95, 2.1]; // allumage de voix, rires, visage, chat, jeu
  // poids de chaque signal à chaque temps fort : fou rire, victoire, mort au pire moment
  var POIDS = [[1, 0.9, 0.7], [1, 0.3, 0], [0.8, 0.5, 1], [0.9, 1, 0.8], [0.15, 1, 1]];
  // extraction de chaque short : la tête de lecture saute au repère, le cadre 9:16 se pose, le short apparaît
  // dans le cadre, s'envole, se pose à sa place
  var EXTRAIT = [
    {saut: 6.55, cadre: 6.8, vue: 7.3, vol: 7.55, pose: 8.2},
    {saut: 8.25, cadre: 8.4, vue: 8.6, vol: 8.8, pose: 9.35},
    {saut: 9.4, cadre: 9.55, vue: 9.75, vol: 9.95, pose: 10.45}
  ];
  var DECALAGE = [-0.025, 0.003, 0.016];   // où le cadre se pose dans chaque scène (fraction de la largeur du moniteur)
  var T_SOUS_TITRES = 11.0;            // les shorts grandissent, les sous-titres défilent
  var T_POST = 13.5;                    // la carte « Post prêt à publier »
  var T_VALIDE = 16.9;                  // le clic sur « Valider »
  var T_DEPART = 17.5;                  // les trois shorts partent
  var T_FIN = 18.2;                     // le carton de fin
  var T_NOIR = 21.45;                   // il s'efface : retour au fond nu
  var ETAPES = [[0.15, 1.4], [1.62, 6.3], [6.55, 10.9], [11.12, 13.25], [13.5, 16.35], [16.6, 17.8]];
  var MOT = 0.34;                       // durée d'un mot de sous-titre
  var AGRANDI = 1.45;                   // 16:9 : taille des shorts pendant les sous-titres et le post
  var GRAND = 1.26, HAUT_GRAND = 124;   // 16:9 : taille et haut de la régie tant qu'elle est seule à l'image
  var T_RANGE = 6.05;                   // 16:9 : elle se range à gauche, les emplacements des shorts apparaissent

  var DOUX = 'cubic-bezier(.3,.7,.2,1)', VA_ET_VIENT = 'cubic-bezier(.6,0,.2,1)', REBOND = 'cubic-bezier(.2,1.5,.4,1)';
  var ELAN = 'cubic-bezier(.5,0,.9,.5)';
  var AMBRE = '#FFC233', FILET = 'rgba(255,255,255,0.14)';

  window.FILM = {duree: DUREE, affiche: AFFICHE, format: FORMAT, langue: LANGUE, pret: false, erreur: null};
  document.documentElement.lang = LANGUE;
  document.body.dataset.format = FORMAT;

  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return [].slice.call((r || document).querySelectorAll(s)); }
  function el(nom, classe, texte) { var e = document.createElement(nom); if (classe) e.className = classe; if (texte != null) e.textContent = texte; return e; }
  function hasard(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; var t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function gauss(x, c, s) { var d = (x - c) / s; return Math.exp(-d * d); }
  function px(n) { return (Math.round(n * 100) / 100) + 'px'; }

  // Une piste : l'état de départ, puis des étapes [début, fin, {propriétés d'arrivée}, courbe]. Entre deux étapes,
  // l'état tient. Début = fin : changement net à cet instant.
  function piste(e, depart, etapes) {
    var etat = Object.assign({}, depart), cles = [], dernier = 0;
    function pose(t, courbe) {
      if (t < dernier - 1e-9 || t > DUREE + 1e-9) throw new Error('piste hors de l\'ordre ou de la durée : ' + t + ' s (' + (e.className && e.className.baseVal != null ? e.className.baseVal : e.className) + ')');
      dernier = t;
      cles.push(Object.assign({offset: Math.min(1, t / DUREE), easing: courbe || 'linear'}, etat));
    }
    pose(0);
    etapes.forEach(function (x) { pose(x[0], x[3] || DOUX); Object.assign(etat, x[2]); pose(x[1]); });
    pose(DUREE);
    return e.animate(cles, {duration: DUREE * 1000, iterations: Infinity});
  }
  // Une suite de changements nets : [[instant, {propriétés}], …]
  function pas(e, depart, suite) { return piste(e, depart, suite.map(function (x) { return [x[0], x[0], x[1]]; })); }
  // Un mouvement qui tourne sans fin ; sa période divise la durée du film, pour que la boucle se raccorde.
  function boucle(e, cles, periode) {
    if (Math.abs(DUREE / periode - Math.round(DUREE / periode)) > 1e-9) throw new Error('période qui ne divise pas la durée : ' + periode);
    return e.animate(cles, {duration: periode * 1000, iterations: Infinity});
  }

  // ───────── les textes ─────────
  function ecrire() {
    qa('[data-t]').forEach(function (e) {
      var v = T[e.dataset.t];
      if (typeof v !== 'string') throw new Error('texte manquant : ' + e.dataset.t + ' (' + LANGUE + ')');
      e.textContent = v;
    });
    qa('[data-sub]').forEach(function (p) {
      T[p.dataset.sub].forEach(function (ligne, i) {
        if (i) p.appendChild(el('br'));
        ligne.forEach(function (mot, j) { if (j) p.appendChild(document.createTextNode(' ')); p.appendChild(el('span', '', mot)); });
      });
    });
    T.titre_valeur.split('').forEach(function (c) { q('.frappe').appendChild(el('span', '', c)); });
    qa('.hs span').forEach(function (e, i) { e.textContent = T.hashtags[i]; });
  }

  // ───────── le compteur de temps du live : une bande de chiffres par colonne ─────────
  // Renvoie les instants du film où le compteur change, avec le temps du live affiché.
  function compteur() {
    var crans = 64, suite = [], i, k;
    for (i = 0; i <= crans; i++) suite.push([LAPSE[0] + (LAPSE[1] - LAPSE[0]) * i / crans, Math.round(TEMPS_LIVE * i / crans)]);
    for (k = 0; k < 3; k++) suite.push([EXTRAIT[k].saut + 0.12, Math.round(TEMPS_LIVE * PICS[k] / FIN_LIVE)]);
    var chiffres = suite.map(function (x) {
      var s = x[1], deux = function (n) { return (n < 10 ? '0' : '') + n; };
      return deux(Math.floor(s / 3600)) + deux(Math.floor(s / 60) % 60) + deux(s % 60);
    });
    var tc = q('.tc');
    for (var c = 0; c < 6; c++) {
      if (c && c % 2 === 0) tc.appendChild(el('span', 'tc__p', ':'));
      var colonne = el('span', 'tc__c'), bande = el('span');
      chiffres.forEach(function (ch) { bande.appendChild(el('i', '', ch[c])); });
      colonne.appendChild(bande); tc.appendChild(colonne);
      pas(bande, {transform: 'translateY(0em)'}, suite.map(function (x, n) { return [x[0], {transform: 'translateY(' + (-n) + 'em)'}]; }).slice(1));
    }
  }

  // ───────── la forme d'onde et la courbe de score (mêmes dessins que static/js/ondes.js) ─────────
  function onde(svg) {
    var b = svg.getBoundingClientRect(), w = Math.round(b.width), h = Math.round(b.height), r = hasard(11);
    var pas_ = 4, n = Math.floor(w / pas_), gris = '', chauds = ['', '', ''], i, k, x, a;
    for (i = 0; i < n; i++) {
      x = (i + 0.5) / n; if (x > FIN_LIVE) break;
      a = 0.09 + 0.17 * r() + 0.07 * Math.abs(Math.sin(i * 0.23));
      for (k = 0; k < 3; k++) a += gauss(x, PICS[k], 0.027) * (0.62 + 0.38 * r());
      a = Math.min(1, a);
      var bh = Math.max(2, Math.round(a * (h - 2))), rect = '<rect x="' + (i * pas_) + '" y="' + Math.round((h - bh) / 2) + '" width="2" height="' + bh + '"/>';
      gris += rect;
      for (k = 0; k < 3; k++) if (x >= CHAUD[k][0] && x <= CHAUD[k][1]) chauds[k] += rect;
    }
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h); svg.setAttribute('preserveAspectRatio', 'none');
    svg.innerHTML = gris + chauds.map(function (c) { return '<g>' + c + '</g>'; }).join('');
    return qa('g', svg);
  }
  function score(svg) {
    var b = svg.getBoundingClientRect(), w = Math.round(b.width), h = Math.round(b.height), r = hasard(5);
    var N = Math.round(w / 2), pts = [], i, k, x, a, force = [0.8, 0.9, 0.86], seuil = 0.6;
    for (i = 0; i <= N; i++) {
      x = i / N; if (x > FIN_LIVE) break;
      a = 0.09 + 0.05 * Math.abs(Math.sin(x * 37)) + 0.03 * (r() - 0.5);
      for (k = 0; k < 3; k++) a += force[k] * gauss(x, PICS[k], 0.034);
      a = Math.max(0, Math.min(1, a));
      pts.push([x * w, (h - 2) - a * (h - 8)]);
    }
    var ligne = pts.map(function (p, j) { return (j ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join('');
    var aire = ligne + 'L' + pts[pts.length - 1][0].toFixed(1) + ' ' + h + 'L0 ' + h + 'Z', ty = (h - 2) - seuil * (h - 8);
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h); svg.setAttribute('preserveAspectRatio', 'none');
    svg.innerHTML = '<path class="a" d="' + aire + '"/><path class="l" d="' + ligne + '"/>' +
      '<clipPath id="haut"><rect x="0" y="0" width="' + w + '" height="' + ty.toFixed(1) + '"/></clipPath>' +
      '<g clip-path="url(#haut)"><path class="ah" d="' + aire + '"/><path class="lh" d="' + ligne + '"/></g>';
    return ty;
  }

  // ───────── le déroulé ─────────
  function construire() {
    var film = q('#film'), cadreFilm = film.getBoundingClientRect();
    function boite(e) { var r = e.getBoundingClientRect(); return {x: r.left - cadreFilm.left, y: r.top - cadreFilm.top, w: r.width, h: r.height}; }

    // dessins et mesures d'abord : aucune animation n'a encore déplacé quoi que ce soit
    var chauds = onde(q('.onde'));
    var zoneScore = q('.tl__s'), ySeuil = score(q('.score'));
    q('.tl__seuil').style.top = px(zoneScore.offsetTop + q('.tl__rev').offsetTop + ySeuil);
    q('.tl__k').style.top = px(zoneScore.offsetTop + q('.tl__rev').offsetTop + 2);
    var mon = q('.mon'), tl = q('.tl'), vu = q('.vu'), regie = q('.regie'), crop = q('.crop'), shorts = q('.shorts');
    var largeurMon = mon.offsetWidth, largeurFrise = tl.offsetWidth;
    var bCrop = boite(crop), bShorts = qa('.short__scr').map(boite), bReperes = qa('.tl__m').map(boite);
    var bRegie = boite(regie), bFrise = boite(tl), bCaps = qa('.cap').map(boite), bBouton = boite(q('.btn')), bPost = boite(q('.post'));
    var lettres = qa('.frappe span').map(function (s) { return s.offsetLeft + s.offsetWidth; });
    var largeurRegle = q('.regle').offsetWidth;
    var tPic = PICS.map(function (p) { return LAPSE[0] + (LAPSE[1] - LAPSE[0]) * p / FIN_LIVE; });
    var sortieRegie = VERTICAL ? T_POST - 0.3 : T_SOUS_TITRES - 0.1;   // 9:16 : elle laisse la place à la carte du post
    var finScene = T_DEPART + 0.3;      // en-tête, carte et lueurs s'effacent avant le carton de fin

    // — fond, en-tête, étapes —
    qa('.lueur--g,.lueur--d').forEach(function (l) { piste(l, {opacity: 0}, [[0, 0.7, {opacity: 1}], [finScene, finScene + 0.4, {opacity: 0}]]); });
    qa('.marque,.regle').forEach(function (e) { piste(e, {opacity: 0}, [[0, 0.4, {opacity: 1}], [finScene, finScene + 0.3, {opacity: 0}]]); });
    piste(q('.regle i'), {transform: 'translateX(0px)'}, [[0, DUREE, {transform: 'translateX(' + px(largeurRegle) + ')'}, 'linear']]);
    qa('.leg').forEach(function (l, i) {
      piste(l, {opacity: 0, transform: 'translateY(14px)'}, [
        [ETAPES[i][0], ETAPES[i][0] + 0.3, {opacity: 1, transform: 'translateY(0px)'}],
        [ETAPES[i][1], ETAPES[i][1] + 0.22, {opacity: 0, transform: 'translateY(-10px)'}, ELAN]]);
    });

    // — la régie entre, puis laisse la place —
    [[mon, 0.05], [tl, 0.14], [vu, 0.22]].forEach(function (x) {
      piste(x[0], {opacity: 0, transform: 'translateY(12px)'}, [[x[1], x[1] + 0.42, {opacity: 1, transform: 'translateY(0px)'}]]);
    });
    // 16:9 : d'abord seule et en grand au milieu de l'image, elle se range à gauche quand les shorts arrivent
    var enGrand = 'translate(0px,0px) scale(1)';
    if (!VERTICAL) enGrand = 'translate(' + px((cadreFilm.width - bRegie.w * GRAND) / 2 - bRegie.x) + ',' + px(HAUT_GRAND - bRegie.y) + ') scale(' + GRAND + ')';
    piste(regie, {opacity: 1, transform: enGrand}, [
      [T_RANGE, T_RANGE + 0.55, {transform: 'translate(0px,0px) scale(1)'}, VA_ET_VIENT],
      [sortieRegie, sortieRegie + 0.4, {opacity: 0, transform: (VERTICAL ? 'translate(0px,-14px)' : 'translate(-36px,0px)') + ' scale(1)'}, ELAN]]);

    // — le live tourne : voyant, compteur, scènes de jeu, webcam —
    boucle(q('.rec'), [{boxShadow: '0 0 0 0 rgba(255,68,56,.7)'}, {boxShadow: '0 0 0 7px rgba(255,68,56,0)', offset: 0.7}, {boxShadow: '0 0 0 7px rgba(255,68,56,0)'}], 2);
    compteur();
    // la scène à l'écran : 0 = l'arène (fou rire), 1 = la course (victoire), 2 = le gardien (mort)
    var plans = [[(tPic[0] + tPic[1]) / 2, 1], [(tPic[1] + tPic[2]) / 2, 2]];
    EXTRAIT.forEach(function (x, k) { plans.push([x.saut + 0.12, k]); });
    qa('.mon__vue svg').forEach(function (s, j) {
      pas(s, {opacity: j === 0 ? 1 : 0}, plans.map(function (p) { return [p[0], {opacity: p[1] === j ? 1 : 0}]; }));
    });
    var mines = [[tPic[0] - 0.12, 'rire'], [tPic[0] + 0.9, 'calme'], [tPic[1] - 0.1, 'rire'], [tPic[1] + 0.8, 'calme'], [tPic[2] - 0.1, 'surprise'],
                 [EXTRAIT[0].saut + 0.12, 'rire'], [EXTRAIT[2].saut + 0.12, 'surprise']];
    qa('.mon__cam svg').forEach(function (s) {
      pas(s, {opacity: s.dataset.cam === 'calme' ? 1 : 0}, mines.map(function (m) { return [m[0], {opacity: m[1] === s.dataset.cam ? 1 : 0}]; }));
      boucle(s, [{transform: 'translateY(0px)'}, {transform: 'translateY(1.6px)'}, {transform: 'translateY(0px)'}], 2);
    });
    var sursauts = [], coups = [], eclairs = [];
    tPic.forEach(function (t) {
      sursauts.push([t - 0.1, t + 0.08, {transform: 'scale(1.16)'}], [t + 0.08, t + 0.5, {transform: 'scale(1)'}, VA_ET_VIENT]);
      coups.push([t - 0.08, t + 0.06, {transform: 'scale(1.05)'}], [t + 0.06, t + 0.45, {transform: 'scale(1)'}, VA_ET_VIENT]);
      eclairs.push([t - 0.05, t + 0.03, {opacity: 0.26}], [t + 0.03, t + 0.4, {opacity: 0}]);
    });
    piste(q('.mon__cam'), {transform: 'scale(1)'}, sursauts);
    piste(q('.mon__vue'), {transform: 'scale(1)'}, coups);
    piste(q('.mon__flash'), {opacity: 0}, eclairs);

    // — la frise : la tête de lecture avance, l'onde et le score se découvrent, trois repères se posent —
    var saute = [[LAPSE[0], LAPSE[1], {transform: 'translateX(' + px(largeurFrise * FIN_LIVE) + ')'}, 'linear']];
    EXTRAIT.forEach(function (x, k) { saute.push([x.saut, x.saut + 0.24, {transform: 'translateX(' + px(largeurFrise * PICS[k]) + ')'}, VA_ET_VIENT]); });
    piste(q('.tl__live'), {transform: 'translateX(0px)'}, saute);
    piste(q('.tl__live'), {opacity: 0}, [[0.35, 0.6, {opacity: 1}]]);
    piste(q('.tl__rev'), {clipPath: 'inset(0 100% 0 0)'}, [[LAPSE[0], LAPSE[1], {clipPath: 'inset(0 ' + (100 - FIN_LIVE * 100) + '% 0 0)'}, 'linear']]);
    qa('.tl__m').forEach(function (m, k) {
      var x = EXTRAIT[k];
      piste(m, {opacity: 0, transform: 'translateY(-16px)'}, [[tPic[k] + 0.28, tPic[k] + 0.54, {opacity: 1, transform: 'translateY(0px)'}, REBOND]]);
      piste(m, {backgroundColor: 'rgba(255,194,51,0.13)'}, [[x.saut, x.saut + 0.2, {backgroundColor: 'rgba(255,194,51,0.45)'}], [x.pose, x.pose + 0.3, {backgroundColor: 'rgba(255,194,51,0.13)'}]]);
      piste(chauds[k], {opacity: 0}, [[tPic[k] + 0.3, tPic[k] + 0.5, {opacity: 1}]]);
    });

    // — les signaux s'allument un à un, puis réagissent aux trois temps forts —
    qa('.vu div').forEach(function (ligne, i) {
      var r = hasard(31 + i * 7), base = 1 + (i % 2), suite = [], t, k, v, dernier = -1;
      function niveau(t0, v0) {
        v0 = Math.max(0, Math.min(8, Math.round(v0)));
        if (v0 === dernier) return;
        dernier = v0;
        suite.push([t0, {transform: 'scaleX(' + v0 / 8 + ')', backgroundColor: v0 >= 5 ? AMBRE : '#F3F1EC'}]);
      }
      for (t = SIGNAUX[i]; t < LAPSE[1] + 0.3; t += 0.08) {
        v = base + (r() * 2 - 0.7);
        for (k = 0; k < 3; k++) v += POIDS[i][k] * 6.2 * gauss(t, tPic[k], 0.26);
        niveau(t, v);
      }
      EXTRAIT.forEach(function (x, n) {
        for (t = x.saut + 0.12; t < (n < 2 ? EXTRAIT[n + 1].saut : sortieRegie + 0.4); t += 0.16) niveau(t, base + POIDS[i][n] * 6 + (r() * 1.6 - 0.8));
      });
      pas(q('b', ligne), {transform: 'scaleX(0)', backgroundColor: '#F3F1EC'}, suite);
      piste(ligne, {opacity: 0.36}, [[SIGNAUX[i], SIGNAUX[i] + 0.18, {opacity: 1}]]);
    });

    // — le cadre 9:16 se pose sur le live et recadre, d'une scène à l'autre —
    var dec = DECALAGE.map(function (d) { return d * largeurMon; });
    piste(crop, {opacity: 0, transform: 'translateX(' + px(dec[0] - 30) + ') scale(1.22)'}, [
      [EXTRAIT[0].cadre, EXTRAIT[0].cadre + 0.26, {opacity: 1, transform: 'translateX(' + px(dec[0] - 30) + ') scale(1)'}],
      [EXTRAIT[0].cadre + 0.28, EXTRAIT[0].vue, {transform: 'translateX(' + px(dec[0]) + ') scale(1)'}, VA_ET_VIENT],
      [EXTRAIT[1].saut + 0.05, EXTRAIT[1].cadre + 0.15, {transform: 'translateX(' + px(dec[1]) + ') scale(1)'}, VA_ET_VIENT],
      [EXTRAIT[2].saut + 0.05, EXTRAIT[2].cadre + 0.15, {transform: 'translateX(' + px(dec[2]) + ') scale(1)'}, VA_ET_VIENT]]);   // il reste posé : il part avec la régie

    // — chaque short apparaît dans le cadre, s'envole vers sa place, et le bus se trace du repère au short —
    var bus = q('.bus'), traits = '';
    if (!VERTICAL) {
      var yBus = bFrise.y + bFrise.h + 24, xPrec = null;
      EXTRAIT.forEach(function (x, k) {
        var xr = (bReperes[k].x + bReperes[k].w / 2).toFixed(1), xs = (bShorts[k].x + bShorts[k].w / 2).toFixed(1);
        var yr = (bFrise.y + bFrise.h).toFixed(1), yc = (bCaps[k].y + bCaps[k].h + 12).toFixed(1);
        var d = 'M' + xr + ' ' + yr + 'V' + yBus + (xPrec == null ? '' : 'M' + xPrec + ' ' + yBus) + 'H' + xs + 'V' + yc;
        traits += '<path pathLength="1" d="' + d + '"/><path class="hd" d="M' + xs + ' ' + (yc - 7) + 'l-3.6 7h7.2z"/>';
        xPrec = xs;
      });
      bus.innerHTML = traits;
      piste(bus, {opacity: 1}, [[sortieRegie, sortieRegie + 0.3, {opacity: 0}]]);
    }
    qa('.short').forEach(function (sh, k) {
      var x = EXTRAIT[k], scr = q('.short__scr', sh), b = bShorts[k];
      var depuis = 'translate(' + px(bCrop.x + dec[k] - b.x) + ',' + px(bCrop.y - b.y) + ') scale(' + (bCrop.w / b.w).toFixed(4) + ')';
      piste(scr, {opacity: 0, transform: depuis}, [
        [x.vue, x.vue + 0.18, {opacity: 1}],
        [x.vol, x.pose, {transform: 'translate(0px,0px) scale(1)'}, VA_ET_VIENT]]);
      piste(scr, {boxShadow: '0 0 0 2px ' + AMBRE}, [[x.pose + 0.1, x.pose + 0.6, {boxShadow: '0 0 0 1px ' + FILET}]]);
      var place = VERTICAL ? 0.3 : T_RANGE + 0.15 + k * 0.08;   // l'emplacement vide du short, en pointillés
      piste(q('.short__vide', sh), {opacity: 0}, [[place, place + 0.35, {opacity: 1}], [x.pose - 0.25, x.pose, {opacity: 0}]]);
      if (!VERTICAL) {
        piste(q('.cap', sh), {opacity: 0, transform: 'translateY(8px)'}, [[x.pose + 0.05, x.pose + 0.4, {opacity: 1, transform: 'translateY(0px)'}]]);
        piste(bus.children[2 * k], {strokeDashoffset: 1}, [[x.vol - 0.1, x.pose + 0.1, {strokeDashoffset: 0}, VA_ET_VIENT]]);
        piste(bus.children[2 * k + 1], {opacity: 0}, [[x.pose, x.pose + 0.15, {opacity: 1}]]);
      }

      // les sous-titres, mot à mot : une première lecture dès le cadre, puis en boucle jusqu'au départ
      var mots = qa('.sub span', sh), n = mots.length, lectures = [x.vue + 0.1], t;
      for (t = T_SOUS_TITRES + 0.75 + k * 0.12; t < T_VALIDE - n * MOT; t += n * MOT + 0.45) lectures.push(t);
      var ombre = '0 .05em 0 #000,0 -.05em 0 #000,.05em 0 0 #000,-.05em 0 0 #000,.04em .04em 0 #000,-.04em .04em 0 #000,.04em -.04em 0 #000,-.04em -.04em 0 #000,0 .14em .22em rgba(0,0,0,.55)';
      var dit = {backgroundColor: AMBRE, color: '#17120A', textShadow: 'none'}, tu = {backgroundColor: 'rgba(255,194,51,0)', color: '#FFFFFF', textShadow: ombre};
      mots.forEach(function (m, i) {
        var suite = [];
        lectures.forEach(function (l, j) {
          if (i === n - 1 && j > 0 && n > 1) suite.push([l, tu]);
          suite.push([l + i * MOT, dit]);
          if (i < n - 1) suite.push([l + (i + 1) * MOT, tu]);
        });
        piste(m, {opacity: 0, transform: 'scale(.6)'}, [[lectures[0] + i * MOT, lectures[0] + i * MOT + 0.14, {opacity: 1, transform: 'scale(1)'}, REBOND]]);
        pas(m, tu, suite);
      });
      // zoom sur le temps fort : un coup de zoom sur le dernier mot de chaque lecture
      var zooms = [[T_SOUS_TITRES + 0.2, T_SOUS_TITRES + 0.7, {transform: 'scale(1.04)'}]];
      lectures.slice(1).forEach(function (l) {
        var fort = l + (n - 1) * MOT;
        zooms.push([fort, fort + 0.16, {transform: 'scale(1.17)'}], [fort + 0.5, fort + 0.85, {transform: 'scale(1.04)'}, VA_ET_VIENT]);
      });
      piste(q('.short__game svg', sh), {transform: 'scale(1)'}, zooms);
      piste(q('.short__bar i', sh), {transform: 'scaleX(0)'}, [[x.pose, T_DEPART, {transform: 'scaleX(1)'}, 'linear']]);

      // validé : l'étiquette « Publié », puis le short part
      var tp = T_VALIDE + 0.22 + k * 0.11, td = T_DEPART + k * 0.1;
      piste(q('.pub', sh), {opacity: 0, transform: 'scale(.5)'}, [[tp, tp + 0.2, {opacity: 1, transform: 'scale(1)'}, REBOND]]);
      piste(sh, {opacity: 1, transform: 'translateY(0px)'}, [[td, td + 0.5, {opacity: 0, transform: 'translateY(-170px)'}, ELAN]]);
    });
    // 16:9 : les trois shorts grandissent au centre, puis se rangent à droite de la carte
    if (!VERTICAL) {
      var large = bShorts[2].x + bShorts[2].w - bShorts[0].x;
      var centre = (bShorts[2].x + bShorts[2].w - large * AGRANDI / 2) - cadreFilm.width / 2;
      piste(shorts, {transform: 'translateX(0px) scale(1)'}, [
        [T_SOUS_TITRES, T_SOUS_TITRES + 0.7, {transform: 'translateX(' + px(-centre) + ') scale(' + AGRANDI + ')'}, VA_ET_VIENT],
        [T_POST - 0.25, T_POST + 0.3, {transform: 'translateX(0px) scale(' + AGRANDI + ')'}, VA_ET_VIENT]]);
    }

    // — la carte « Post prêt à publier » se remplit —
    var post = q('.post'), t0 = T_POST + 0.55, frappe = 0.036;
    piste(post, {opacity: 0, transform: 'translateY(18px)'}, [[T_POST + 0.18, T_POST + 0.55, {opacity: 1, transform: 'translateY(0px)'}], [finScene, finScene + 0.35, {opacity: 0}]]);
    qa('.frappe span').forEach(function (s, i) { pas(s, {opacity: 0}, [[t0 + i * frappe, {opacity: 1}]]); });
    var finFrappe = t0 + lettres.length * frappe;
    pas(q('.caret'), {opacity: 0, transform: 'translateX(0px)'}, [[t0 - 0.2, {opacity: 1}]].concat(
      lettres.map(function (xl, i) { return [t0 + i * frappe, {transform: 'translateX(' + px(xl) + ')'}]; }), [[finFrappe + 0.3, {opacity: 0}]]));
    var th = finFrappe + 0.12;
    qa('.hs span').forEach(function (s, i) { piste(s, {opacity: 0, transform: 'scale(.7)'}, [[th + i * 0.17, th + i * 0.17 + 0.2, {opacity: 1, transform: 'scale(1)'}, REBOND]]); });
    var tm = th + 0.65;
    piste(q('.th__on'), {opacity: 0}, [[tm, tm + 0.15, {opacity: 1}]]);
    piste(q('.th__ok'), {opacity: 0, transform: 'scale(.3)'}, [[tm + 0.05, tm + 0.25, {opacity: 1, transform: 'scale(1)'}, REBOND]]);
    var tn = tm + 0.3;
    qa('.net i b').forEach(function (c, i) { piste(c, {opacity: 0, transform: 'scale(.4)'}, [[tn + i * 0.17, tn + i * 0.17 + 0.18, {opacity: 1, transform: 'scale(1)'}, REBOND]]); });
    var tb = tn + 0.5, bouton = q('.btn');
    if (tb + 0.2 > T_VALIDE - 0.1) throw new Error('la carte n\'est pas remplie avant le clic : ' + tb.toFixed(2) + ' s');
    piste(bouton, {opacity: 0.4}, [[tb, tb + 0.2, {opacity: 1}]]);
    piste(bouton, {transform: 'scale(1)', backgroundColor: AMBRE}, [
      [T_VALIDE, T_VALIDE + 0.09, {transform: 'scale(.93)', backgroundColor: '#FFD772'}],
      [T_VALIDE + 0.12, T_VALIDE + 0.34, {transform: 'scale(1)', backgroundColor: AMBRE}, REBOND]]);
    piste(q('.btn__rond'), {opacity: 0, transform: 'scale(.9)'}, [[T_VALIDE + 0.04, T_VALIDE + 0.04, {opacity: 0.95}], [T_VALIDE + 0.04, T_VALIDE + 0.55, {opacity: 0, transform: 'scale(1.35)'}]]);
    // le pointeur vient presser le bouton
    var cx = bBouton.x + bBouton.w * 0.62, cy = bBouton.y + bBouton.h * 0.56, ici = 'translate(' + px(cx) + ',' + px(cy) + ')';
    var dou = 'translate(' + px(bPost.x + bPost.w * 0.42) + ',' + px(bPost.y + bPost.h + (VERTICAL ? -70 : 46)) + ')';
    piste(q('.curseur'), {opacity: 0, transform: dou + ' scale(1)'}, [
      [T_VALIDE - 0.8, T_VALIDE - 0.65, {opacity: 1}],
      [T_VALIDE - 0.65, T_VALIDE - 0.12, {transform: ici + ' scale(1)'}, VA_ET_VIENT],
      [T_VALIDE, T_VALIDE + 0.09, {transform: ici + ' scale(.84)'}],
      [T_VALIDE + 0.12, T_VALIDE + 0.3, {transform: ici + ' scale(1)'}, REBOND],
      [T_VALIDE + 0.45, T_VALIDE + 0.7, {opacity: 0}]]);

    // — le carton de fin, puis le fond nu : la boucle se raccorde —
    piste(q('.fin'), {opacity: 0}, [[T_FIN, T_FIN + 0.05, {opacity: 1}], [T_NOIR, T_NOIR + 0.45, {opacity: 0}, 'ease-in']]);
    piste(q('.lueur--c'), {opacity: 0}, [[T_FIN, T_FIN + 0.8, {opacity: 1}]]);
    piste(q('.fin__cadre'), {strokeDashoffset: 1}, [[T_FIN + 0.05, T_FIN + 0.55, {strokeDashoffset: 0}, VA_ET_VIENT]]);
    piste(q('.fin__vert'), {opacity: 0, transform: 'translate(9px,0px)'}, [[T_FIN + 0.4, T_FIN + 0.7, {opacity: 1, transform: 'translate(0px,0px)'}, REBOND]]);
    piste(q('.fin__nom'), {clipPath: 'inset(-20% 100% -20% 0)', transform: 'translateX(-14px)'}, [[T_FIN + 0.5, T_FIN + 0.95, {clipPath: 'inset(-20% 0% -20% 0)', transform: 'translateX(0px)'}]]);
    [[q('.fin__l1'), T_FIN + 1.0], [q('.fin__l2'), T_FIN + 1.3]].forEach(function (x) {
      piste(x[0], {opacity: 0, transform: 'translateY(14px)'}, [[x[1], x[1] + 0.35, {opacity: 1, transform: 'translateY(0px)'}]]);
    });
  }

  try {
    ecrire();
    document.body.getBoundingClientRect();   // la mise en page demande les polices…
    document.fonts.ready.then(function () {  // …et la scène ne se construit qu'une fois chargées (mesures justes)
      try {
        var chargees = {};
        document.fonts.forEach(function (f) { if (f.status === 'loaded') chargees[f.family.replace(/["']/g, '')] = true; });
        if (!chargees['Archivo'] || !chargees['Chivo Mono']) throw new Error('polices du film absentes');
        construire();
        window.FILM.pret = true;
      } catch (e) { window.FILM.erreur = String(e && e.stack || e); console.error(e); }
    });
  } catch (e) { window.FILM.erreur = String(e && e.stack || e); console.error(e); }
})();
