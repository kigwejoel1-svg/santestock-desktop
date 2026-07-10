"""Génère une icône placeholder (croix pharmaceutique) pour la version desktop.
À exécuter une seule fois pour produire build/icon.png (1024x1024), point de départ
pour electron-icon-builder. Remplaçable plus tard par un vrai logo sans toucher au
reste de la configuration (voir DESKTOP.md)."""

from PIL import Image, ImageDraw

SIZE = 1024
DARK_SLATE = (15, 23, 42, 255)      # #0f172a — identique au fond de navbar de l'appli
PRIMARY_GREEN = (16, 185, 129, 255)  # #10b981 — couleur d'accent de l'appli
WHITE = (255, 255, 255, 255)

img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# Fond : carré arrondi dans la couleur sombre de la navbar
margin = int(SIZE * 0.04)
radius = int(SIZE * 0.22)
draw.rounded_rectangle(
    [margin, margin, SIZE - margin, SIZE - margin],
    radius=radius,
    fill=DARK_SLATE,
)

# Cercle central dans la couleur d'accent (rappelle le point vert de la navbar)
circle_margin = int(SIZE * 0.16)
draw.ellipse(
    [circle_margin, circle_margin, SIZE - circle_margin, SIZE - circle_margin],
    fill=PRIMARY_GREEN,
)

# Croix pharmaceutique blanche, centrée
bar_thickness = int(SIZE * 0.12)
bar_length = int(SIZE * 0.42)
cx, cy = SIZE // 2, SIZE // 2
draw.rounded_rectangle(
    [cx - bar_length // 2, cy - bar_thickness // 2, cx + bar_length // 2, cy + bar_thickness // 2],
    radius=bar_thickness // 4,
    fill=WHITE,
)
draw.rounded_rectangle(
    [cx - bar_thickness // 2, cy - bar_length // 2, cx + bar_thickness // 2, cy + bar_length // 2],
    radius=bar_thickness // 4,
    fill=WHITE,
)

img.save("icon.png")
print("Icone generee : icon.png")
