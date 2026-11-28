// Textes du film, par langue. Une autre langue : copier le bloc « en », traduire, puis
//   python -m scripts.film.capturer --langues <code>
// Les sous-titres (sub1…sub3) sont des lignes de mots : un mot = une case surlignée à son tour.
// Espace insécable ( ) avant « ! » et « ? » en français.
window.TEXTES = {
  fr: {
    etape1: "Ton live tourne.",
    etape2: "VoilaClip repère les temps forts.",
    etape3: "Il recadre en vertical.",
    etape4: "Il sous-titre mot à mot.",
    etape5: "Il prépare le post.",
    etape6: "Tu valides d'un clic.",
    direct: "En direct",
    signaux: "Signaux", voix: "Voix", rires: "Rires", visage: "Visage", chat: "Chat", jeu: "Jeu",
    score: "Score",
    short1: "Fou rire", short1s: "Rires · chat",
    short2: "Victoire", short2s: "Jeu · voix",
    short3: "Mort au pire moment", short3s: "Jeu · visage",
    sub1: [["J'en", "peux"], ["plus !"]],
    sub2: [["Allez !"], ["Ça passe !"]],
    sub3: [["Non non"], ["non…"]],
    banniere: "Victoire",
    post: "Post prêt à publier",
    titre: "Titre", miniature: "Miniature", publication: "Publication",
    titre_valeur: "Ce fou rire m'a achevé",
    hashtags: ["#fourire", "#gaming", "#shorts"],
    valider: "Valider",
    publie: "Publié",
    fin1: "Tes lives deviennent des shorts.",
    fin2: "Tu valides, il publie."
  },
  en: {
    etape1: "Your stream is live.",
    etape2: "VoilaClip spots the highlights.",
    etape3: "It reframes them to vertical.",
    etape4: "It captions word by word.",
    etape5: "It drafts the post.",
    etape6: "You approve in one click.",
    direct: "Live",
    signaux: "Signals", voix: "Voice", rires: "Laughs", visage: "Face", chat: "Chat", jeu: "Game",
    score: "Score",
    short1: "Laughing fit", short1s: "Laughs · chat",
    short2: "Victory", short2s: "Game · voice",
    short3: "Worst-timed death", short3s: "Game · face",
    sub1: [["I", "can't"], ["breathe!"]],
    sub2: [["Come on!"], ["Yes yes!"]],
    sub3: [["No no"], ["no…"]],
    banniere: "Victory",
    post: "Post ready to publish",
    titre: "Title", miniature: "Thumbnail", publication: "Publish to",
    titre_valeur: "This laugh finished me",
    hashtags: ["#laughing", "#gaming", "#shorts"],
    valider: "Approve",
    publie: "Published",
    fin1: "Your streams become shorts.",
    fin2: "You approve, it publishes."
  }
};
