# Threshold S&C App

App Streamlit de uso interno del gimnasio Threshold S&C y sus equipos (club de
handball y clientes online): carga de entrenamiento, bienestar, evaluaciones de
salto y fuerza, y reportes PDF/Excel que dicen lo mismo que el dashboard.

## Correrla local

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Los archivos se cargan desde la barra lateral. Sin configuración extra se guarda
en el store local. Para Supabase, copiar `.streamlit/secrets.example.toml` a
`.streamlit/secrets.toml` y completar las claves.

## Vistas

- **Hoy**: alertas, señales ejecutivas y carga semanal del equipo.
- **Atleta**: resumen, evaluación, carga y bienestar, fuerza y recorrido.
- **Equipo**: mapa y cuadrantes, carga del grupo y rankings.
- **No-Plataforma**: evaluaciones fuera de la plataforma de fuerza (MyJump).
- **Reportes**: vista previa y exportación del PDF y del Excel.
- **Datos**: historial guardado (revisar, descargar, recortar, sincronizar), MyJump y catálogo pliométrico.

Las reglas para trabajar en el código están en `CLAUDE.md`. La documentación
histórica quedó en `docs/archivo/`.
