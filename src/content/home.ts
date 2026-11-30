import type { Locale } from "@/content/site";

export type WorkItem = {
  slug: "ciento" | "relay" | "next" | "careerflow";
  name: string;
  tagline: string;
  stack: string;
  image: string;
};

export type AdSample = {
  id: "hibika" | "nuvare" | "teobra";
  brand: string;
  detail: string;
  label: string;
};

/** Merged pull requests in external public repositories, verified on GitHub on 2026-11-16. */
export const mergedPullRequestCount = 12;

export const mergedRepositories = [
  { name: "Apache Maka", href: "https://github.com/apache/maka/pull/2989" },
  {
    name: "Apache Fineract",
    href: "https://github.com/apache/fineract-backoffice-ui/pull/475",
  },
  { name: "Reticle", href: "https://github.com/reticlehq/reticle/pull/278" },
  {
    name: "Clarvia",
    href: "https://github.com/clarvia-org/clarvia-graph/pull/269",
  },
  { name: "BlueHex", href: "https://github.com/codesydney/bluehex/pull/29" },
  { name: "Agenta", href: "https://github.com/Agenta-AI/agenta/pull/6224" },
  {
    name: "OWASP CVE Lite",
    href: "https://github.com/OWASP/cve-lite-cli/pull/1204",
  },
  {
    name: "HybridOps",
    href: "https://github.com/hybridops-tech/hybridops-core/pull/389",
  },
  { name: "Sotto", href: "https://github.com/getsotto/sotto/pull/293" },
  { name: "edaprep", href: "https://github.com/bijay-odyssey/edaprep/pull/58" },
  {
    name: "VS Code Agent Bell",
    href: "https://github.com/chahe-dridi/vscode-agent-bell/pull/166",
  },
] as const;

const workImages = {
  ciento: "/projects/ciento/ciento-home.png",
  relay: "/projects/relay/relay-failure-lab.png",
  next: "/projects/next-queue/landing-page.png",
  careerflow: "/projects/careerflow/careerflow-dashboard-desktop.png",
} as const;

/** Screens on the homepage 3D carousel, in spin order. */
const heroImages = {
  ciento: "/projects/ciento/ciento-home.png",
  relay: "/projects/relay/relay-landing.png",
  next: "/projects/next-queue/landing-page.png",
  careerflow: "/projects/careerflow/careerflow-dashboard-desktop.png",
  relayLab: "/projects/relay/relay-failure-lab.png",
  nextStaff: "/projects/next-queue/staff-board.png",
} as const;

const copy = {
  en: {
    homeLabel: "Oniel Alejo Feliz",
    hero: {
      facing: "Now facing",
      open: "Open case",
      drag: "Drag to spin",
      panels: [
        {
          slug: "ciento",
          name: "Ciento",
          desc: "Membership platform for businesses and members.",
          image: heroImages.ciento,
        },
        {
          slug: "relay",
          name: "Relay",
          desc: "Webhooks that survive failures.",
          image: heroImages.relay,
        },
        {
          slug: "next",
          name: "Next",
          desc: "Live queues for staff, customers and screens.",
          image: heroImages.next,
        },
        {
          slug: "careerflow",
          name: "CareerFlow",
          desc: "Applications, deadlines and resumes in one place.",
          image: heroImages.careerflow,
        },
        {
          slug: "relay",
          name: "Relay",
          desc: "The Failure Lab: break deliveries on purpose and watch them recover.",
          image: heroImages.relayLab,
        },
        {
          slug: "next",
          name: "Next",
          desc: "The staff board that moves every queue in real time.",
          image: heroImages.nextStaff,
        },
      ],
    },
    ads: {
      id: "ads",
      eyebrow: "AI ads for businesses",
      titleTop: "Ads that stop",
      titleBottom: "the scroll.",
      intro:
        "Short vertical ads for your product, from one photo to a finished spot with motion, type and sound.",
      chips: ["Reels", "TikTok", "Shorts", "EN / ES"],
      soundOn: "Sound on",
      soundOff: "Sound off",
      soundLabel: "Toggle sound for the",
      spec: "Sample ads · brands created for this portfolio",
      steps: [
        {
          title: "Your product photo",
          text: "Plus what you sell and who buys it.",
        },
        {
          title: "Script and shot list",
          text: "A hook in the first second, three scenes, one message.",
        },
        {
          title: "Generated scenes",
          text: "Each shot built from your real product.",
        },
        {
          title: "Edit, type and sound",
          text: "Logo, offer and music, ready to post.",
        },
      ],
      cta: "Get an ad for your business",
      ctaSubject: "An ad for my business",
      ctaNote: "English or Spanish · 9:16 for Reels, TikTok and Shorts",
      samples: [
        {
          id: "hibika",
          brand: "Hibika",
          detail: "Sparkling drink · 15s",
          label: "Hibika sparkling hibiscus water ad",
        },
        {
          id: "nuvare",
          brand: "Nuvare",
          detail: "Perfume · 19s",
          label: "Nuvare perfume ad",
        },
        {
          id: "teobra",
          brand: "Teobra",
          detail: "Dark chocolate · 15s",
          label: "Teobra dark chocolate ad",
        },
      ],
    },
    animation: {
      id: "shorts",
      eyebrow: "3D animation",
      titleTop: "Stories that",
      titleBottom: "move in 3D.",
      intro:
        "Animated vertical Shorts with block-style characters: the world, the characters, the camera and the edit, made from script to final render.",
      chips: ["Three.js", "Remotion", "Roblox Studio"],
      spec: "15-second previews · episodes of the GoldenTuun Shorts channel",
      episodes: [
        {
          id: "parents",
          title: "Every Parent Is Super While You Watch",
          tools: "Three.js · Remotion",
          label: "Every Parent Is Super While You Watch, 15-second preview",
        },
        {
          id: "pets",
          title: "Every Pet Grows With Your Love",
          tools: "Three.js · Remotion",
          label: "Every Pet Grows With Your Love, 15-second preview",
        },
        {
          id: "costume",
          title: "You Become Whatever Costume You Wear",
          tools: "Roblox Studio",
          label: "You Become Whatever Costume You Wear, 15-second preview",
        },
      ],
    },
    models: {
      id: "3d",
      eyebrow: "3D modeling · Blender",
      titleTop: "Objects you can",
      titleBottom: "turn around.",
      intro:
        "Products, furniture, game props and characters, built in Blender and exported to glTF for the web, AR and game engines. Drag to rotate them, scroll or pinch to zoom in.",
      chips: ["Blender", "glTF", "Web & AR", "Game-ready"],
      hint: "Drag to rotate",
      keyboardHint: "Type on your keyboard or tap the keys",
      typingLabel: "Typed text:",
      typingPlaceholder: "start typing…",
      loading: "Loading 3D model",
      listLabel: "Choose a model",
      animationsLabel: "Animations",
      colorwaysLabel: "Colorways",
      spec: "Modeled, lit and exported for the web · designs and brands made for this portfolio",
      animations: {
        Idle: "Idle",
        Wave: "Wave",
        Spin: "Spin",
        Explode: "Exploded view",
      } as Record<string, string>,
      colorways: {
        Tomato: "Tomato",
        Cobalt: "Cobalt",
        Mint: "Mint",
      } as Record<string, string>,
      items: [
        {
          id: "headphones",
          name: "Headphones",
          detail: "Product · 3 colorways",
          alt: "3D model of plip over-ear wireless headphones in tomato red with a mint button; they also come in cobalt and mint",
        },
        {
          id: "perfume",
          name: "Nuvare bottle",
          detail: "Modeled from the ad's packshot",
          alt: "3D model of the Nuvare Nuit d'Ambre perfume bottle with amber liquid, a faceted black cap and a gold collar",
        },
        {
          id: "armchair",
          name: "Lounge chair",
          detail: "Furniture · real scale for AR",
          alt: "3D model of a curved lounge chair in terracotta corduroy with channel tufting, sitting in an oak tray base",
        },
        {
          id: "gameprop",
          name: "Apothecary cart",
          detail: "Game-ready · 9.4k tris · hand-painted",
          alt: "Stylized 3D model of a travelling apothecary's cart with a striped awning, potion bottles, a hanging lantern and a sign",
        },
        {
          id: "keyboard",
          name: "Keyboard",
          detail: "Mechanical · type to try it",
          alt: "Interactive 3D mechanical keyboard: each key you press on your own keyboard presses the same key on the model",
        },
        {
          id: "robot",
          name: "Robot",
          detail: "Rigged mascot with animations",
          alt: "Floating 3D robot mascot with a dark visor and green eyes",
        },
      ],
    },
    reel: {
      id: "animation",
      eyebrow: "Animation · 2D · 3D · VFX",
      titleTop: "Ten seconds",
      titleBottom: "is plenty.",
      intro:
        "Short pieces, each in its own style: character animation, motion graphics, pixel art, clay-style 3D, stylized VFX and Roblox Studio work.",
      chips: ["2D", "3D", "Pixel art", "VFX", "Roblox"],
      play: "Play",
      pause: "Pause",
      spec: "Original characters and sample brands created for this portfolio",
      cue: "Scroll. Each piece takes over the page.",
      skip: "Skip the animation reel",
      act: "Act",
      pieces: "pieces",
      indexLabel: "Jump to a piece",
      indexButton: "Pieces",
      playVideo: "Play video",
      pauseVideo: "Pause video",
      open: "Open",
      close: "Close",
      endEyebrow: "End of reel",
      endTitleTop: "That's",
      endTitleBottom: "the reel.",
      replay: "Watch it again",
      acts: [
        { group: "2D", titleTop: "Flat,", titleBottom: "on purpose." },
        { group: "3D", titleTop: "Volume,", titleBottom: "turned up." },
        { group: "VFX", titleTop: "Effects that", titleBottom: "land." },
        { group: "Roblox", titleTop: "Snow day", titleBottom: "in Studio." },
      ],
      items: [
        {
          id: "dragon",
          medium: "2D character animation",
          name: "Tizón's birthday",
          detail: "Mid-century cartoon, animated on twos",
          label:
            "2D animation: a small dragon in a party hat tries to blow out his birthday candle and sets the cake on fire",
          extra: {
            href: "/reel/extras/dragon-model-sheet.jpg",
            label: "Model sheet",
          },
        },
        {
          id: "sulk",
          medium: "Motion graphics",
          name: "SULK",
          detail: "Kinetic type spot for a plant app with a grudge",
          label:
            "Motion graphics spot: bold black and chartreuse type for SULK, a plant-watering app narrated by a passive-aggressive ficus",
          extra: {
            href: "/reel/extras/sulk-styleframes.jpg",
            label: "Style frames",
          },
        },
        {
          id: "frog",
          medium: "Pixel art · sprites",
          name: "Frog courier",
          detail: "Rainy village loop and game-ready sprite sheets",
          label:
            "Pixel art animation: a frog courier in a yellow raincoat runs through a rainy village at dusk and delivers a letter to a snail",
          extra: {
            href: "/reel/extras/frog-sprites.png",
            label: "Sprite sheets",
          },
        },
        {
          id: "robot",
          medium: "3D character animation",
          name: "The last piece",
          detail: "Clay-style miniature at 12 poses per second",
          label:
            "3D animation in a clay miniature style: a small robot finishes a tower of blocks and the star on top lands on its head",
          extra: null,
        },
        {
          id: "portal",
          medium: "Stylized VFX · 3D",
          name: "The summoning",
          detail: "Cel-shaded energy, impact frames and a tiny punchline",
          label:
            "Stylized 3D effects: a desert stone arch charges up and opens a cyan portal, and a tiny stone guardian walks out",
          extra: {
            href: "/reel/extras/portal-breakdown.jpg",
            label: "VFX breakdown",
          },
        },
        {
          id: "plip",
          medium: "3D product spot",
          name: "plip",
          detail: "Color-block ad · rotate the headphones in the 3D section",
          label:
            "3D product ad: plip headphones bounce across solid tomato, cobalt and mint backgrounds with close-ups of stitching and mesh",
          extra: null,
        },
        {
          id: "vfx",
          medium: "2D game VFX",
          name: "Training dummy",
          detail: "Five effects delivered as sprite sheets",
          label:
            "2D game effects: hit, slash, explosion, lightning and heal effects on a grumpy training dummy",
          extra: {
            href: "/reel/extras/vfx-sprite-sheets.jpg",
            label: "Sprite sheets",
          },
        },
        {
          id: "roblox-emotes",
          medium: "Roblox Studio · R15",
          name: "Winter emotes",
          detail: "Snowball Throw and Frosty Shiver, with VFX",
          label:
            "Roblox animation: a character throws a snowball and shivers in the cold, two R15 emotes with effects",
          extra: null,
        },
        {
          id: "roblox-finishers",
          medium: "Roblox Studio · Luau",
          name: "Weapon finishers",
          detail: "Frostbite and Ember, scripted effects",
          label:
            "Roblox effects: an ice finisher freezes and shatters a character, and a fire finisher burns one to ash",
          extra: null,
        },
      ],
    },
    gameUi: {
      id: "game-ui",
      eyebrow: "Game UI · design system",
      titleTop: "Interfaces",
      titleBottom: "drawn in ink.",
      intro:
        "Hachure is a UI kit for a slow cartography game invented for this portfolio: menu, HUD, field book, atlas, settings and results, all built from one set of components.",
      chips: ["6 screens", "Components", "24 icons", "Prototype"],
      name: "Hachure",
      tagline: "A slow survey of the Quillet Isles",
      label:
        "Walkthrough of the Hachure game UI: main menu, in-game HUD with a compass bearing, the atlas and a region-charted results screen",
      play: "Play",
      pause: "Pause",
      contents: [
        "Six screens at 1920×1080",
        "Component sheet with every state",
        "24 ink-line icons in SVG and PNG",
        "Day and Lamplight themes",
      ],
      prototype: "Try the prototype",
      prototypeNote: "Interactive · best on desktop",
      components: "Component sheet",
      screensLabel: "Screens",
      screens: [
        { id: "01-main-menu", name: "Main menu" },
        { id: "02-hud", name: "HUD" },
        { id: "03-field-book", name: "Field book" },
        { id: "04-atlas", name: "Atlas" },
        { id: "05-settings", name: "Settings" },
        { id: "06-region-charted", name: "Region charted" },
      ],
    },
    work: {
      id: "work",
      title: "Selected work",
      year: "2026",
      caseLabel: "case study",
      items: [
        {
          slug: "ciento",
          name: "Ciento",
          tagline: "Membership platform for businesses and members",
          stack: "Next.js · FastAPI",
          image: workImages.ciento,
        },
        {
          slug: "relay",
          name: "Relay",
          tagline: "Webhooks that survive failures",
          stack: "Cloudflare Workers · Queues",
          image: workImages.relay,
        },
        {
          slug: "next",
          name: "Next",
          tagline: "Live queues for staff, customers and screens",
          stack: "Next.js · Supabase Realtime",
          image: workImages.next,
        },
        {
          slug: "careerflow",
          name: "CareerFlow",
          tagline: "Applications, deadlines and resumes in one place",
          stack: "Next.js · Prisma",
          image: workImages.careerflow,
        },
      ],
      more: "Shopify work",
    },
    openSource: {
      id: "open-source",
      title: "pull requests merged in other people's codebases.",
      more: "See my GitHub",
    },
    contact: {
      titleTop: "¿Hablamos?",
      titleBottom: "Let's talk.",
      email: "Email me",
      resume: "Résumé",
    },
  },
  es: {
    homeLabel: "Oniel Alejo Feliz",
    hero: {
      facing: "Ahora al frente",
      open: "Abrir caso",
      drag: "Arrastra para girar",
      panels: [
        {
          slug: "ciento",
          name: "Ciento",
          desc: "Plataforma de membresías para negocios y miembros.",
          image: heroImages.ciento,
        },
        {
          slug: "relay",
          name: "Relay",
          desc: "Webhooks que sobreviven a los fallos.",
          image: heroImages.relay,
        },
        {
          slug: "next",
          name: "Next",
          desc: "Colas en vivo para personal, clientes y pantallas.",
          image: heroImages.next,
        },
        {
          slug: "careerflow",
          name: "CareerFlow",
          desc: "Postulaciones, fechas límite y currículums en un solo lugar.",
          image: heroImages.careerflow,
        },
        {
          slug: "relay",
          name: "Relay",
          desc: "El Failure Lab: rompe entregas a propósito y mira cómo se recuperan.",
          image: heroImages.relayLab,
        },
        {
          slug: "next",
          name: "Next",
          desc: "El tablero del personal que mueve cada cola en tiempo real.",
          image: heroImages.nextStaff,
        },
      ],
    },
    ads: {
      id: "anuncios",
      eyebrow: "Anuncios con IA para negocios",
      titleTop: "Anuncios que frenan",
      titleBottom: "el scroll.",
      intro:
        "Anuncios verticales cortos para tu producto: de una foto a un spot terminado, con movimiento, textos y sonido.",
      chips: ["Reels", "TikTok", "Shorts", "ES / EN"],
      soundOn: "Con sonido",
      soundOff: "Sin sonido",
      soundLabel: "Activar o quitar el sonido del",
      spec: "Anuncios de muestra · marcas creadas para este portafolio",
      steps: [
        {
          title: "Tu foto del producto",
          text: "Y qué vendes y a quién.",
        },
        {
          title: "Guion y planos",
          text: "Un gancho en el primer segundo, tres escenas, un mensaje.",
        },
        {
          title: "Escenas generadas",
          text: "Cada plano parte de tu producto real.",
        },
        {
          title: "Montaje, textos y sonido",
          text: "Logo, oferta y música, listo para publicar.",
        },
      ],
      cta: "Quiero un anuncio para mi negocio",
      ctaSubject: "Un anuncio para mi negocio",
      ctaNote: "En español o inglés · 9:16 para Reels, TikTok y Shorts",
      samples: [
        {
          id: "hibika",
          brand: "Hibika",
          detail: "Bebida con gas · 15 s",
          label: "Anuncio de Hibika, agua con gas de jamaica",
        },
        {
          id: "nuvare",
          brand: "Nuvare",
          detail: "Perfume · 19 s",
          label: "Anuncio del perfume Nuvare",
        },
        {
          id: "teobra",
          brand: "Teobra",
          detail: "Chocolate negro · 15 s",
          label: "Anuncio del chocolate negro Teobra",
        },
      ],
    },
    animation: {
      id: "shorts",
      eyebrow: "Animación 3D",
      titleTop: "Historias que",
      titleBottom: "se mueven en 3D.",
      intro:
        "Shorts verticales animados con personajes de bloques: el mundo, los personajes, la cámara y la edición, del guion al render final.",
      chips: ["Three.js", "Remotion", "Roblox Studio"],
      spec: "Avances de 15 segundos · episodios del canal de Shorts GoldenTuun",
      episodes: [
        {
          id: "parents",
          title: "Every Parent Is Super While You Watch",
          tools: "Three.js · Remotion",
          label: "Every Parent Is Super While You Watch, avance de 15 segundos",
        },
        {
          id: "pets",
          title: "Every Pet Grows With Your Love",
          tools: "Three.js · Remotion",
          label: "Every Pet Grows With Your Love, avance de 15 segundos",
        },
        {
          id: "costume",
          title: "You Become Whatever Costume You Wear",
          tools: "Roblox Studio",
          label: "You Become Whatever Costume You Wear, avance de 15 segundos",
        },
      ],
    },
    models: {
      id: "3d",
      eyebrow: "Modelado 3D · Blender",
      titleTop: "Objetos que",
      titleBottom: "puedes girar.",
      intro:
        "Productos, muebles, props de juego y personajes hechos en Blender y exportados a glTF para la web, AR y motores de juego. Arrastra para girarlos y usa la rueda o pellizca para acercarte.",
      chips: ["Blender", "glTF", "Web y AR", "Listo para juego"],
      hint: "Arrastra para girar",
      keyboardHint: "Escribe en tu teclado o toca las teclas",
      typingLabel: "Texto escrito:",
      typingPlaceholder: "empieza a escribir…",
      loading: "Cargando modelo 3D",
      listLabel: "Elige un modelo",
      animationsLabel: "Animaciones",
      colorwaysLabel: "Colores",
      spec: "Modelado, iluminación y exportación para la web · diseños y marcas creados para este portafolio",
      animations: {
        Idle: "Reposo",
        Wave: "Saludar",
        Spin: "Girar",
        Explode: "Despiece",
      } as Record<string, string>,
      colorways: {
        Tomato: "Tomate",
        Cobalt: "Cobalto",
        Mint: "Menta",
      } as Record<string, string>,
      items: [
        {
          id: "headphones",
          name: "Audífonos",
          detail: "Producto · 3 colores",
          alt: "Modelo 3D de los audífonos inalámbricos plip en rojo tomate con un botón menta; también vienen en cobalto y menta",
        },
        {
          id: "perfume",
          name: "Frasco Nuvare",
          detail: "Modelado desde la foto del anuncio",
          alt: "Modelo 3D del frasco de perfume Nuvare Nuit d'Ambre con líquido ámbar, tapón negro facetado y collar dorado",
        },
        {
          id: "armchair",
          name: "Sillón lounge",
          detail: "Mueble · escala real para AR",
          alt: "Modelo 3D de un sillón curvo de pana terracota con canales, sobre una base de roble en forma de bandeja",
        },
        {
          id: "gameprop",
          name: "Carrito de boticario",
          detail: "Listo para juego · 9,4k triángulos · pintado a mano",
          alt: "Modelo 3D estilizado de un carrito de boticario ambulante con toldo a rayas, frascos de pociones, un farol colgante y un letrero",
        },
        {
          id: "keyboard",
          name: "Teclado",
          detail: "Mecánico · escribe para probarlo",
          alt: "Teclado mecánico 3D interactivo: cada tecla que presionas en tu teclado se presiona en el modelo",
        },
        {
          id: "robot",
          name: "Robot",
          detail: "Mascota con rig y animaciones",
          alt: "Robot mascota en 3D que flota con un visor oscuro y ojos verdes",
        },
      ],
    },
    reel: {
      id: "animacion",
      eyebrow: "Animación · 2D · 3D · VFX",
      titleTop: "Diez segundos",
      titleBottom: "bastan.",
      intro:
        "Piezas cortas, cada una con su propio estilo: animación de personajes, motion graphics, pixel art, 3D estilo plastilina, VFX estilizados y trabajo en Roblox Studio.",
      chips: ["2D", "3D", "Pixel art", "VFX", "Roblox"],
      play: "Reproducir",
      pause: "Pausar",
      spec: "Personajes originales y marcas de muestra creados para este portafolio",
      cue: "Baja. Cada pieza se adueña de la página.",
      skip: "Saltar el reel de animación",
      act: "Acto",
      pieces: "piezas",
      indexLabel: "Ir a una pieza",
      indexButton: "Piezas",
      playVideo: "Reproducir video",
      pauseVideo: "Pausar video",
      open: "Abrir",
      close: "Cerrar",
      endEyebrow: "Fin del reel",
      endTitleTop: "Eso es",
      endTitleBottom: "el reel.",
      replay: "Verlo otra vez",
      acts: [
        { group: "2D", titleTop: "Plano,", titleBottom: "a propósito." },
        { group: "3D", titleTop: "Volumen,", titleBottom: "a tope." },
        { group: "VFX", titleTop: "Efectos que", titleBottom: "pegan." },
        {
          group: "Roblox",
          titleTop: "Día de nieve",
          titleBottom: "en Studio.",
        },
      ],
      items: [
        {
          id: "dragon",
          medium: "Animación 2D de personaje",
          name: "El cumpleaños de Tizón",
          detail: "Cartoon de mediados de siglo, animado a dos",
          label:
            "Animación 2D: un dragoncito con gorro de fiesta intenta soplar la vela de su pastel y le prende fuego",
          extra: {
            href: "/reel/extras/dragon-model-sheet.jpg",
            label: "Hoja del personaje",
          },
        },
        {
          id: "sulk",
          medium: "Motion graphics",
          name: "SULK",
          detail:
            "Spot de tipografía cinética para una app de plantas rencorosa",
          label:
            "Spot de motion graphics: tipografía negra y chartreuse para SULK, una app de riego narrada por un ficus pasivo-agresivo",
          extra: {
            href: "/reel/extras/sulk-styleframes.jpg",
            label: "Fotogramas clave",
          },
        },
        {
          id: "frog",
          medium: "Pixel art · sprites",
          name: "Rana cartera",
          detail: "Bucle de un pueblo con lluvia y sprites listos para juego",
          label:
            "Animación en pixel art: una rana cartera con impermeable amarillo cruza un pueblo con lluvia al anochecer y le entrega una carta a un caracol",
          extra: {
            href: "/reel/extras/frog-sprites.png",
            label: "Hojas de sprites",
          },
        },
        {
          id: "robot",
          medium: "Animación 3D de personaje",
          name: "La última pieza",
          detail: "Miniatura estilo plastilina a 12 poses por segundo",
          label:
            "Animación 3D estilo plastilina: un robot pequeño termina una torre de bloques y la estrella de arriba le cae en la cabeza",
          extra: null,
        },
        {
          id: "portal",
          medium: "VFX estilizado · 3D",
          name: "La invocación",
          detail: "Energía con cel shading, impact frames y un remate diminuto",
          label:
            "Efectos 3D estilizados: un arco de piedra en el desierto se carga y abre un portal cian, y de él sale un guardián de piedra diminuto",
          extra: {
            href: "/reel/extras/portal-breakdown.jpg",
            label: "Desglose de VFX",
          },
        },
        {
          id: "plip",
          medium: "Spot 3D de producto",
          name: "plip",
          detail:
            "Anuncio de bloques de color · gira los audífonos en la sección 3D",
          label:
            "Anuncio 3D de producto: los audífonos plip rebotan sobre fondos tomate, cobalto y menta, con primeros planos de costuras y malla",
          extra: null,
        },
        {
          id: "vfx",
          medium: "VFX 2D para juegos",
          name: "Muñeco de entrenamiento",
          detail: "Cinco efectos entregados como hojas de sprites",
          label:
            "Efectos 2D para juegos: golpe, corte, explosión, rayo y curación sobre un muñeco de entrenamiento gruñón",
          extra: {
            href: "/reel/extras/vfx-sprite-sheets.jpg",
            label: "Hojas de sprites",
          },
        },
        {
          id: "roblox-emotes",
          medium: "Roblox Studio · R15",
          name: "Emotes de invierno",
          detail: "Snowball Throw y Frosty Shiver, con VFX",
          label:
            "Animación en Roblox: un personaje lanza una bola de nieve y tirita de frío, dos emotes R15 con efectos",
          extra: null,
        },
        {
          id: "roblox-finishers",
          medium: "Roblox Studio · Luau",
          name: "Finishers de arma",
          detail: "Frostbite y Ember, efectos programados",
          label:
            "Efectos en Roblox: un finisher de hielo congela y rompe a un personaje, y uno de fuego lo reduce a cenizas",
          extra: null,
        },
      ],
    },
    gameUi: {
      id: "ui-juego",
      eyebrow: "UI de juego · sistema de diseño",
      titleTop: "Interfaces",
      titleBottom: "dibujadas a tinta.",
      intro:
        "Hachure es un kit de UI para un juego tranquilo de cartografía inventado para este portafolio: menú, HUD, cuaderno de campo, atlas, ajustes y resultados, todo hecho con un solo set de componentes.",
      chips: ["6 pantallas", "Componentes", "24 iconos", "Prototipo"],
      name: "Hachure",
      tagline: "A slow survey of the Quillet Isles",
      label:
        "Recorrido por la UI de Hachure: menú principal, HUD en partida con el rumbo de la brújula, el atlas y la pantalla de región cartografiada",
      play: "Reproducir",
      pause: "Pausar",
      contents: [
        "Seis pantallas a 1920×1080",
        "Hoja de componentes con todos los estados",
        "24 iconos de línea de tinta en SVG y PNG",
        "Temas Día y Lamplight",
      ],
      prototype: "Probar el prototipo",
      prototypeNote: "Interactivo · mejor en escritorio",
      components: "Hoja de componentes",
      screensLabel: "Pantallas",
      screens: [
        { id: "01-main-menu", name: "Menú principal" },
        { id: "02-hud", name: "HUD" },
        { id: "03-field-book", name: "Cuaderno de campo" },
        { id: "04-atlas", name: "Atlas" },
        { id: "05-settings", name: "Ajustes" },
        { id: "06-region-charted", name: "Región cartografiada" },
      ],
    },
    work: {
      id: "proyectos",
      title: "Proyectos",
      year: "2026",
      caseLabel: "caso de estudio",
      items: [
        {
          slug: "ciento",
          name: "Ciento",
          tagline: "Plataforma de membresías para negocios y miembros",
          stack: "Next.js · FastAPI",
          image: workImages.ciento,
        },
        {
          slug: "relay",
          name: "Relay",
          tagline: "Webhooks que sobreviven a los fallos",
          stack: "Cloudflare Workers · Queues",
          image: workImages.relay,
        },
        {
          slug: "next",
          name: "Next",
          tagline: "Colas en vivo para personal, clientes y pantallas",
          stack: "Next.js · Supabase Realtime",
          image: workImages.next,
        },
        {
          slug: "careerflow",
          name: "CareerFlow",
          tagline:
            "Postulaciones, fechas límite y currículums en un solo lugar",
          stack: "Next.js · Prisma",
          image: workImages.careerflow,
        },
      ],
      more: "Trabajo con Shopify",
    },
    openSource: {
      id: "codigo-abierto",
      title: "pull requests aceptados en código de otros equipos.",
      more: "Ver mi GitHub",
    },
    contact: {
      titleTop: "¿Hablamos?",
      titleBottom: "Let's talk.",
      email: "Escríbeme",
      resume: "Currículum",
    },
  },
} as const;

export function homeCopy(locale: Locale) {
  return copy[locale];
}
