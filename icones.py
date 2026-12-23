"""Ícones em SVG (traço, 24x24) usados nos selos e cartões. Sem dependências."""

_TRACOS = {
    'relogio': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'panela': '<path d="M4 10h16l-1.5 8a2 2 0 0 1-2 1.6H7.5a2 2 0 0 1-2-1.6zM2 10h20M9 6c0-1 1-1.5 1-2.5M13 6c0-1 1-1.5 1-2.5"/>',
    'camarao': '<path d="M4.5 8.5c3-5 14-5 15 3.5.6 5-4 8-8.5 6.5"/><path d="M4.5 8.5c2 3.5 8 1.5 9.5 4.5.8 1.8-1 4-3 5.5"/><path d="M11 18.5l-4.5.5 2 2.5M4.5 8.5L2.5 4M9 5.5l.5 5M14 5.3l-1.5 5M18.5 9l-4.7 3"/>',
    'ok': '<circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.8 2.8L16.5 9.5"/>',
    'cancelado': '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    'moto': '<circle cx="5.5" cy="17" r="3"/><circle cx="18.5" cy="17" r="3"/><path d="M8.5 17h5l3-6h-4M13 6h3l2.5 8M5.5 14l3-4h4"/>',
    'floco': '<path d="M12 2v20M4.2 7l15.6 10M4.2 17L19.8 7"/><path d="M9.5 4l2.5 2 2.5-2M9.5 20l2.5-2 2.5 2M3.6 10.5l3.1-.5-1-3M18.3 13.5l-3.1.5 1 3M3.6 13.5l3.1.5-1 3M18.3 10.5l-3.1-.5 1-3"/>',
    'folha': '<path d="M5 19c0-8 5-14 15-14 0 10-6 15-14 15"/><path d="M5 19l7-7"/>',
    'estrela': '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
    'nota': '<path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h5"/>',
    'sacola': '<path d="M5 8h14l-1 12H6zM9 8V6a3 3 0 0 1 6 0v2"/>',
    'calendario': '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    'moeda': '<circle cx="12" cy="12" r="9"/><path d="M14.8 9.2c-.5-.8-1.5-1.2-2.8-1.2-1.6 0-2.8.8-2.8 2s1.2 1.6 2.8 2 2.8.8 2.8 2-1.2 2-2.8 2c-1.3 0-2.4-.5-2.9-1.3M12 6.5v11"/>',
}


NOMES = frozenset(_TRACOS)


def svg(nome, tamanho=18):
    """SVG inline que herda a cor do texto ao redor (currentColor)."""
    return (f'<svg width="{tamanho}" height="{tamanho}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" style="flex:none">{_TRACOS[nome]}</svg>')
