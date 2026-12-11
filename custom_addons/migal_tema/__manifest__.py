{
    'name': 'MIGAL | Tema Plano de obra',
    'version': '19.0.1.0.0',
    'summary': 'Tipografía, colores, menú con iconos por área e inicio por etapas',
    'license': 'LGPL-3',
    'author': 'Equipo MIGAL',
    'depends': ['migal_ui', 'migal_agente'],
    'assets': {
        'web._assets_primary_variables': [
            ('after', 'migal_ui/static/src/paleta.scss', 'migal_tema/static/src/variables.scss'),
        ],
        'web.assets_backend': [
            'migal_tema/static/src/fuentes.scss',
            'migal_tema/static/src/base.scss',
            'migal_tema/static/src/estructura.scss',
            'migal_tema/static/src/vistas.scss',
            'migal_tema/static/src/inicio.scss',
            'migal_tema/static/src/asistente.scss',
            'migal_tema/static/src/menu.js',
            'migal_tema/static/src/menu.xml',
            'migal_tema/static/src/inicio.js',
            'migal_tema/static/src/inicio.xml',
        ],
        'web.assets_frontend': [
            'migal_tema/static/src/fuentes.scss',
            'migal_tema/static/src/acceso.scss',
        ],
    },
    'installable': True,
}
