const { dataset } = document.documentElement, on = (query) => matchMedia(query).matches
dataset.theme = /^#(light|dark)$/.exec(location.hash)?.[1] ?? (on('(prefers-color-scheme: dark)') ? 'dark' : 'light')
dataset.motion = on('(prefers-reduced-motion: reduce)') ? 'reduced' : 'full'
