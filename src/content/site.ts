export const siteConfig = {
  name: "Oniel Alejo Feliz",
  title: "Software Engineer",
  location: "Tampa, Florida",
  email: "Onielbf10@gmail.com",
  siteUrl: "https://onielalejofeliz.space",
  githubUrl: "https://github.com/XonkelX",
  linkedinUrl: "https://www.linkedin.com/in/oniel-alejo-feliz-45b293312",
  resumeUrl: "/oniel-alejo-feliz-software-engineer-resume.pdf",
} as const;

export type Locale = "en" | "es";

export const navigation = [
  { label: "Work", href: "/#work" },
  { label: "AI Ads", href: "/#ads" },
  { label: "Animation", href: "/#animation" },
  { label: "3D", href: "/#3d" },
  { label: "Game UI", href: "/#game-ui" },
  { label: "Open source", href: "/#open-source" },
] as const;

export const spanishNavigation = [
  { label: "Proyectos", href: "/es#proyectos" },
  { label: "Anuncios IA", href: "/es#anuncios" },
  { label: "Animación", href: "/es#animacion" },
  { label: "3D", href: "/es#3d" },
  { label: "UI de juego", href: "/es#ui-juego" },
  { label: "Código abierto", href: "/es#codigo-abierto" },
] as const;

export function navigationFor(locale: Locale) {
  return locale === "es" ? spanishNavigation : navigation;
}
