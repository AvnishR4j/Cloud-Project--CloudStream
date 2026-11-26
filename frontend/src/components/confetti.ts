/** A small confetti burst (Web Animations API, no dependency). Respects reduced-motion settings. */
export function confetti(origin?: { x: number; y: number }) {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const colors = ['#4f46e5', '#818cf8', '#10b981', '#f59e0b', '#0ea5e9']
  const x = origin?.x ?? window.innerWidth / 2
  const y = origin?.y ?? window.innerHeight / 3
  for (let i = 0; i < 36; i++) {
    const el = document.createElement('span')
    const size = 6 + Math.random() * 6
    Object.assign(el.style, {
      position: 'fixed',
      left: `${x}px`,
      top: `${y}px`,
      width: `${size}px`,
      height: `${size * 0.6}px`,
      background: colors[i % colors.length],
      borderRadius: '2px',
      pointerEvents: 'none',
      zIndex: '100',
    })
    document.body.appendChild(el)
    const angle = Math.random() * Math.PI * 2
    const dist = 80 + Math.random() * 140
    el.animate(
      [
        { transform: 'translate(0,0) rotate(0deg)', opacity: 1 },
        {
          transform: `translate(${Math.cos(angle) * dist}px, ${Math.sin(angle) * dist + 160}px) rotate(${Math.random() * 720}deg)`,
          opacity: 0,
        },
      ],
      { duration: 1100 + Math.random() * 500, easing: 'cubic-bezier(.2,.7,.4,1)' },
    ).onfinish = () => el.remove()
  }
}
