import streamlit as st
import pandas as pd
import altair as alt
import gspread
from gspread.utils import rowcol_to_a1
from google.oauth2.service_account import Credentials
from datetime import datetime
from zoneinfo import ZoneInfo
import unicodedata
import re

# --- CONFIGURACION DE PAGINA ---
st.set_page_config(page_title="Panel de Control - Garage 2", layout="wide")

st.markdown("""
    <style>
    .block-container { padding-top: 2.8rem; padding-bottom: 2rem; }
    h1, h2, h3 { font-weight: 600; letter-spacing: -0.02em; color: #1E293B; }
    div[data-testid="stMetric"] {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        padding: 12px 16px;
        border-radius: 8px;
    }
    </style>
""", unsafe_allow_html=True)

# --- PARAMETROS ---
SHEET_ID = "1LSJmXt8RB-NdS_RGxzt4KUUXep6bskLa_uVLVjBl4Tw"
ZONA_CHILE = ZoneInfo("America/Santiago")

MESES_ES = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
    5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
    9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre"
}

def ahora_chile():
    return datetime.now(ZONA_CHILE)

def normalizar_texto(texto):
    if pd.isna(texto):
        return ""
    s = str(texto).strip().upper()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return s

def limpiar_monto(valor):
    if pd.isna(valor) or str(valor).strip() == "":
        return 0
    texto = str(valor).strip()
    texto = re.sub(r'[.,]00$', '', texto)
    solo_num = re.sub(r'[^\d-]', '', texto)
    try:
        return int(solo_num) if solo_num and solo_num != "-" else 0
    except:
        return 0

def formato_pesos(valor):
    return f"${int(valor):,}".replace(",", ".")

# --- CONEXION GOOGLE SHEETS ---
@st.cache_resource
def conectar_sheets(sheet_id):
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive"
    ]
    creds = Credentials.from_service_account_info(st.secrets["gcp_service_account"], scopes=scopes)
    client = gspread.authorize(creds)
    return client.open_by_key(sheet_id)

def obtener_o_crear_hoja(sh, nombre, encabezados):
    objetivo = nombre.strip().upper()
    for ws in sh.worksheets():
        if ws.title.strip().upper() == objetivo:
            return ws
    ws = sh.add_worksheet(title=nombre, rows="1000", cols=str(len(encabezados)))
    ws.append_row(encabezados)
    return ws

def obtener_hoja_camiones(sh):
    hojas = sh.worksheets()
    for ws in hojas:
        if ws.title.strip().upper() in ["GASTOS", "CIERRES"]:
            continue
        encabezados = [h.strip().upper() for h in ws.row_values(1)]
        if "PATENTE" in encabezados:
            return ws
    for ws in hojas:
        if ws.title.strip().upper() not in ["GASTOS", "CIERRES"]:
            return ws
    return sh.get_worksheet(0)

def marcar_filas_como_pagado(filas):
    if not filas:
        return
    sh = conectar_sheets(SHEET_ID)
    ws = obtener_hoja_camiones(sh)
    headers = [h.strip() for h in ws.row_values(1)]
    if "ESTADO" in headers:
        col_est_idx = headers.index("ESTADO") + 1
        actualizaciones = [
            {"range": rowcol_to_a1(int(f), col_est_idx), "values": [["PAGADO"]]}
            for f in filas
        ]
        ws.batch_update(actualizaciones)

@st.cache_data(ttl=15)
def cargar_datos(sheet_id):
    sh = conectar_sheets(sheet_id)
    nombre_archivo = sh.title

    # 1. Hoja principal de camiones (detectada automaticamente)
    ws_cam = obtener_hoja_camiones(sh)
    nombre_hoja_cam = ws_cam.title
    datos_cam = ws_cam.get_all_values()
    if len(datos_cam) > 1:
        headers = [h.strip() for h in datos_cam[0]]
        df_cam = pd.DataFrame(datos_cam[1:], columns=headers)
        df_cam["FILA_SHEET"] = range(2, len(datos_cam) + 1)
    else:
        df_cam = pd.DataFrame(columns=[
            "ID", "PATENTE", "NOMBRE", "TELEFONO",
            "FECHA HORA ENTRADA", "FECHA HORA SALIDA",
            "ESTADO", "TOTAL COBRADO", "FILA_SHEET"
        ])

    for col in ["ID", "PATENTE", "NOMBRE", "TELEFONO", "FECHA HORA ENTRADA", "FECHA HORA SALIDA", "ESTADO", "TOTAL COBRADO"]:
        if col not in df_cam.columns:
            df_cam[col] = ""

    for col in ["FECHA HORA ENTRADA", "FECHA HORA SALIDA"]:
        df_cam[col + "_DT"] = pd.to_datetime(df_cam[col], format="mixed", dayfirst=True, errors="coerce")

    df_cam["MONTO_NUM"] = df_cam["TOTAL COBRADO"].apply(limpiar_monto)
    df_cam["PATENTE"] = df_cam["PATENTE"].astype(str).str.strip().str.upper()
    df_cam["NOMBRE"] = df_cam["NOMBRE"].astype(str).str.strip()
    df_cam["ESTADO"] = df_cam["ESTADO"].astype(str).str.strip().str.upper()
    df_cam["ESTADO_NORM"] = df_cam["ESTADO"].apply(normalizar_texto)

    # 2. Hoja de Gastos (ignora mayusculas/espacios)
    ws_gas = obtener_o_crear_hoja(sh, "GASTOS", ["ID", "FECHA", "HORA", "DESCRIPCION", "MONTO"])
    datos_gas = ws_gas.get_all_values()
    if len(datos_gas) > 1:
        h_gas = [h.strip() for h in datos_gas[0]]
        df_gas = pd.DataFrame(datos_gas[1:], columns=h_gas)
        df_gas["FILA_SHEET"] = range(2, len(datos_gas) + 1)
    else:
        df_gas = pd.DataFrame(columns=["ID", "FECHA", "HORA", "DESCRIPCION", "MONTO", "FILA_SHEET"])

    col_monto_g = next((c for c in df_gas.columns if "MONTO" in c.upper() or "PRECIO" in c.upper() or "TOTAL" in c.upper()), "MONTO")
    col_fecha_g = next((c for c in df_gas.columns if "FECHA" in c.upper()), "FECHA")
    df_gas["MONTO_NUM"] = df_gas[col_monto_g].apply(limpiar_monto) if col_monto_g in df_gas.columns else 0
    if col_fecha_g in df_gas.columns:
        df_gas["FECHA_DT"] = pd.to_datetime(df_gas[col_fecha_g], format="mixed", dayfirst=True, errors="coerce").dt.normalize()
    else:
        df_gas["FECHA_DT"] = pd.NaT

    # 3. Hoja de Cierres
    ws_cie = obtener_o_crear_hoja(sh, "CIERRES", ["FECHA", "HORA_CIERRE", "INGRESO_AL_CIERRE", "GASTO_AL_CIERRE", "NETO_AL_CIERRE"])
    datos_cie = ws_cie.get_all_values()
    if len(datos_cie) > 1:
        df_cie = pd.DataFrame(datos_cie[1:], columns=[h.strip() for h in datos_cie[0]])
    else:
        df_cie = pd.DataFrame(columns=["FECHA", "HORA_CIERRE", "INGRESO_AL_CIERRE", "GASTO_AL_CIERRE", "NETO_AL_CIERRE"])

    return df_cam, df_gas, df_cie, nombre_archivo, nombre_hoja_cam

# --- ENCABEZADO Y CONTROLES ---
st.title("Control de Operaciones - Garage 2")

try:
    df_cam, df_gas, df_cie, nombre_archivo, nombre_hoja_cam = cargar_datos(SHEET_ID)
    st.caption(f"Planilla conectada: {nombre_archivo}  |  Pestana de camiones: {nombre_hoja_cam}")
except Exception as e:
    st.error(f"Error de conexion con Google Sheets: {e}")
    st.stop()

col_fecha, col_btn, col_esp = st.columns([1.5, 1.2, 3], vertical_alignment="bottom")
fecha_sel = col_fecha.date_input("Fecha de consulta", ahora_chile().date())
if col_btn.button("Actualizar datos", type="primary", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

fecha_str = fecha_sel.strftime("%Y-%m-%d")

# --- PROCESAMIENTO DEL DIA SELECCIONADO ---
fecha_ts = pd.Timestamp(fecha_sel)
df_cam["FECHA_MOV_DT"] = df_cam["FECHA HORA SALIDA_DT"].fillna(df_cam["FECHA HORA ENTRADA_DT"])

movimientos_dia = df_cam[df_cam["FECHA_MOV_DT"].dt.normalize() == fecha_ts].copy()
pagados_dia = movimientos_dia[movimientos_dia["ESTADO_NORM"] == "PAGADO"].copy()
volveran_dia = movimientos_dia[movimientos_dia["ESTADO_NORM"].str.contains("VOLVERA", na=False)].copy()

entraron_dia = df_cam[df_cam["FECHA HORA ENTRADA_DT"].dt.normalize() == fecha_ts].copy()
salieron_dia = df_cam[df_cam["FECHA HORA SALIDA_DT"].dt.normalize() == fecha_ts].copy()
quedaron_dia = entraron_dia[
    entraron_dia["FECHA HORA SALIDA_DT"].isna() | (entraron_dia["FECHA HORA SALIDA_DT"].dt.normalize() > fecha_ts)
].copy()

gastos_dia = df_gas[df_gas["FECHA_DT"] == fecha_ts].copy()

# Totales (ignorando VOLVERA en ingresos y neto)
ingreso_total_dia = pagados_dia["MONTO_NUM"].sum()
gasto_total_dia = gastos_dia["MONTO_NUM"].sum() if not gastos_dia.empty else 0
neto_dia = ingreso_total_dia - gasto_total_dia
cant_volveran = len(volveran_dia)
monto_volveran = volveran_dia["MONTO_NUM"].sum()

# --- LOGICA DE CIERRE DE CAJA (HASTA 23:59:59 HORA SANTIAGO) ---
cierre_hoy = df_cie[df_cie["FECHA"] == fecha_str]
caja_cerrada = not cierre_hoy.empty

ingreso_hasta_cierre = ingreso_total_dia
ingreso_post_cierre = 0
hora_cierre_str = ""

if caja_cerrada:
    ultimo_cierre = cierre_hoy.iloc[-1]
    hora_cierre_str = str(ultimo_cierre["HORA_CIERRE"]).strip()
    dt_cierre = pd.to_datetime(f"{fecha_str} {hora_cierre_str}", errors="coerce")
    dt_medianoche = pd.to_datetime(f"{fecha_str} 23:59:59")

    if pd.notna(dt_cierre):
        dt_pagos = pagados_dia["FECHA_MOV_DT"]
        ingreso_hasta_cierre = pagados_dia[dt_pagos <= dt_cierre]["MONTO_NUM"].sum()
        ingreso_post_cierre = pagados_dia[(dt_pagos > dt_cierre) & (dt_pagos <= dt_medianoche)]["MONTO_NUM"].sum()

cols_vista = [c for c in ["ID", "PATENTE", "NOMBRE", "TELEFONO", "FECHA HORA ENTRADA", "FECHA HORA SALIDA", "ESTADO", "TOTAL COBRADO"] if c in df_cam.columns]
cols_completas_cam = [c for c in df_cam.columns if c not in ["FECHA HORA ENTRADA_DT", "FECHA HORA SALIDA_DT", "MONTO_NUM", "ESTADO_NORM", "FECHA_MOV_DT", "FECHA_MOV", "FILA_SHEET"]]

# ==============================================================================
# PESTAÑAS PRINCIPALES
# ==============================================================================
t_resumen, t_mov, t_gastos, t_editar, t_pendientes, t_univ = st.tabs([
    "Resumen Principal",
    "Movimientos del Dia",
    "Gastos",
    "Editar / Eliminar",
    "Pendientes por Mes",
    "Buscador Universal"
])

# 1. RESUMEN PRINCIPAL
with t_resumen:
    st.subheader(f"Resumen Ejecutivo - {fecha_sel.strftime('%d/%m/%Y')}")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Ingreso total del dia (Pagado)", formato_pesos(ingreso_total_dia))
    k2.metric("Gastos del dia", formato_pesos(gasto_total_dia))
    k3.metric("Total neto (sin Volvera)", formato_pesos(neto_dia))
    k4.metric("Volvera (Aparte)", formato_pesos(monto_volveran))

    st.write("")

    col_flujo, col_cierre = st.columns([1.4, 1.6])

    with col_flujo:
        st.markdown("**Flujo de camiones del dia**")
        f1, f2, f3, f4 = st.columns(4)
        f1.metric("Entraron", len(entraron_dia))
        f2.metric("Salieron", len(salieron_dia))
        f3.metric("Se quedaron", len(quedaron_dia))
        f4.metric("Volvera", cant_volveran)

    with col_cierre:
        st.markdown("**Control de cierre de caja (Hora Santiago)**")
        if caja_cerrada:
            cc1, cc2, cc3 = st.columns(3)
            cc1.metric("Hora de cierre", hora_cierre_str[:5] + " hrs")
            cc2.metric("Ingresado al cierre", formato_pesos(ingreso_hasta_cierre))
            cc3.metric("Entro post-cierre (hasta 00:00)", formato_pesos(ingreso_post_cierre))
        else:
            c_info, c_act = st.columns([2, 1])
            c_info.info("Caja abierta. Al presionar cerrar caja se fijara la hora actual de Santiago para contar lo que entre hasta las 00:00 hrs.")
            if c_act.button("Cerrar caja ahora", type="primary", use_container_width=True):
                sh = conectar_sheets(SHEET_ID)
                ws_cie = obtener_o_crear_hoja(sh, "CIERRES", ["FECHA", "HORA_CIERRE", "INGRESO_AL_CIERRE", "GASTO_AL_CIERRE", "NETO_AL_CIERRE"])
                hora_actual = ahora_chile().strftime("%H:%M:%S")
                ws_cie.append_row([fecha_str, hora_actual, int(ingreso_total_dia), int(gasto_total_dia), int(neto_dia)])
                st.cache_data.clear()
                st.rerun()

    st.divider()

    st.subheader("Salidas de camiones por hora del dia")
    if not salieron_dia.empty:
        salidas_hora = salieron_dia["FECHA HORA SALIDA_DT"].dt.hour.value_counts().reindex(range(24), fill_value=0).reset_index()
        salidas_hora.columns = ["HORA_NUM", "CANTIDAD"]
        salidas_hora["HORA"] = salidas_hora["HORA_NUM"].apply(lambda h: f"{h:02d}:00")

        barras = alt.Chart(salidas_hora).mark_bar(
            color="#2563EB",
            cornerRadiusTopLeft=3,
            cornerRadiusTopRight=3
        ).encode(
            x=alt.X("HORA:O", sort=None, title="Hora del dia (Chile)", axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("CANTIDAD:Q", title="Camiones que salieron", axis=alt.Axis(tickMinStep=1)),
            tooltip=[
                alt.Tooltip("HORA:O", title="Hora"),
                alt.Tooltip("CANTIDAD:Q", title="Salidas")
            ]
        )

        etiquetas = barras.mark_text(
            align="center",
            baseline="bottom",
            dy=-4,
            color="#1E293B",
            fontSize=11
        ).encode(
            text=alt.condition(alt.datum.CANTIDAD > 0, alt.Text("CANTIDAD:Q"), alt.value(""))
        )

        grafico_horas = (barras + etiquetas).properties(height=320).configure_view(strokeWidth=0)
        st.altair_chart(grafico_horas, use_container_width=True)
    else:
        st.info("Aun no se registran salidas de camiones en esta fecha para mostrar el grafico por hora.")

# 2. MOVIMIENTOS DEL DIA
with t_mov:
    col_pag, col_vol = st.columns([1.4, 1])

    with col_pag:
        df_p_ver = pagados_dia.sort_values(by="FECHA_MOV_DT", ascending=False)
        st.subheader(f"Pagados del dia ({len(df_p_ver)})")
        if not df_p_ver.empty:
            st.dataframe(df_p_ver[cols_vista], use_container_width=True, hide_index=True)
        else:
            st.caption("Sin pagos registrados en esta fecha.")

    with col_vol:
        df_v_ver = volveran_dia.sort_values(by="FECHA_MOV_DT", ascending=False)
        st.subheader(f"Volvera ({len(df_v_ver)})")
        if not df_v_ver.empty:
            cols_vol = [c for c in ["PATENTE", "NOMBRE", "TELEFONO", "FECHA HORA SALIDA", "TOTAL COBRADO"] if c in df_v_ver.columns]
            st.dataframe(df_v_ver[cols_vol], use_container_width=True, hide_index=True)
        else:
            st.caption("Sin camiones marcados como Volvera en esta fecha.")

    st.divider()
    sub_ent, sub_sal, sub_que = st.tabs([
        f"Entraron ({len(entraron_dia)})",
        f"Salieron ({len(salieron_dia)})",
        f"Se quedaron ({len(quedaron_dia)})"
    ])

    with sub_ent:
        if not entraron_dia.empty:
            st.dataframe(entraron_dia[cols_vista], use_container_width=True, hide_index=True)
        else:
            st.caption("Sin entradas registradas en esta fecha.")

    with sub_sal:
        if not salieron_dia.empty:
            st.dataframe(salieron_dia[cols_vista], use_container_width=True, hide_index=True)
        else:
            st.caption("Sin salidas registradas en esta fecha.")

    with sub_que:
        if not quedaron_dia.empty:
            st.dataframe(quedaron_dia[cols_vista], use_container_width=True, hide_index=True)
        else:
            st.caption("Todos los camiones que entraron hoy ya registran salida.")

# 3. GASTOS (SOLO DEL DIA, SIN COLUMNA DE FOTO + EDITAR / ELIMINAR)
with t_gastos:
    st.subheader(f"Gastos del dia - {fecha_sel.strftime('%d/%m/%Y')}")
    cols_g_ver = [
        c for c in gastos_dia.columns
        if c not in ["MONTO_NUM", "FECHA_DT", "FILA_SHEET"]
        and "FOTO" not in c.upper()
        and "VISTA" not in c.upper()
    ]

    if not gastos_dia.empty:
        st.dataframe(gastos_dia.iloc[::-1][cols_g_ver], use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("Editar o eliminar un gasto del dia")

        col_desc_g = next((c for c in df_gas.columns if "DESC" in c.upper() or "DETALLE" in c.upper()), "DESCRIPCION")
        col_fecha_g = next((c for c in df_gas.columns if "FECHA" in c.upper()), "FECHA")
        col_monto_g = next((c for c in df_gas.columns if "MONTO" in c.upper() or "PRECIO" in c.upper() or "TOTAL" in c.upper()), "MONTO")

        df_g_rev = gastos_dia.iloc[::-1]
        opciones_g = {
            f"Fila {r['FILA_SHEET']} | {r.get(col_desc_g, '')} | {formato_pesos(r['MONTO_NUM'])}": r["FILA_SHEET"]
            for _, r in df_g_rev.iterrows()
        }
        sel_g = st.selectbox("Selecciona el gasto a modificar:", list(opciones_g.keys()))
        fila_g = opciones_g[sel_g]
        reg_g = gastos_dia[gastos_dia["FILA_SHEET"] == fila_g].iloc[0]

        with st.form("form_editar_gasto"):
            eg1, eg2, eg3 = st.columns([1.2, 2.5, 1.2])
            n_fecha_g = eg1.text_input("Fecha", value=str(reg_g.get(col_fecha_g, "")))
            n_desc_g = eg2.text_input("Descripcion", value=str(reg_g.get(col_desc_g, "")))
            n_monto_g = eg3.number_input("Monto ($)", min_value=0, step=500, value=int(reg_g["MONTO_NUM"]))

            if st.form_submit_button("Guardar cambios del gasto", type="primary"):
                sh = conectar_sheets(SHEET_ID)
                ws_g = obtener_o_crear_hoja(sh, "GASTOS", ["ID", "FECHA", "HORA", "DESCRIPCION", "MONTO"])
                h_g = [h.strip() for h in ws_g.row_values(1)]
                cambios_g = {col_fecha_g: n_fecha_g.strip(), col_desc_g: n_desc_g.strip(), col_monto_g: int(n_monto_g)}
                for cname, val in cambios_g.items():
                    if cname in h_g:
                        ws_g.update_cell(fila_g, h_g.index(cname) + 1, val)
                st.cache_data.clear()
                st.success("Gasto actualizado.")
                st.rerun()

        conf_del_g = st.checkbox(f"Confirmar eliminacion permanente del gasto en fila {fila_g}")
        if st.button("Eliminar gasto", disabled=not conf_del_g):
            sh = conectar_sheets(SHEET_ID)
            ws_g = obtener_o_crear_hoja(sh, "GASTOS", ["ID", "FECHA", "HORA", "DESCRIPCION", "MONTO"])
            ws_g.delete_rows(fila_g)
            st.cache_data.clear()
            st.success("Gasto eliminado.")
            st.rerun()
    else:
        st.info("No hay gastos registrados para esta fecha.")

# 4. EDITAR / ELIMINAR UNIVERSAL
with t_editar:
    st.subheader("Edicion y eliminacion universal de registros")
    filtro_ed = st.text_input("Buscar en todo el historial (Patente, Nombre o ID):", key="filtro_ed_univ").strip().upper()

    df_ed = df_cam.copy()
    if filtro_ed:
        mask_ed = (
            df_ed["PATENTE"].str.contains(filtro_ed, na=False) |
            df_ed["NOMBRE"].str.upper().str.contains(filtro_ed, na=False) |
            df_ed["ID"].astype(str).str.upper().str.contains(filtro_ed, na=False)
        )
        df_ed = df_ed[mask_ed]
        st.caption(f"Mostrando {len(df_ed)} coincidencias en todo el historial.")
    else:
        df_ed = df_ed.tail(80)
        st.caption("Mostrando los ultimos 80 registros. Usa el buscador de arriba para encontrar cualquier fecha anterior.")

    df_ed = df_ed.iloc[::-1]

    if not df_ed.empty:
        opciones = {
            f"Fila {r['FILA_SHEET']} | {r.get('PATENTE', '')} | {r.get('NOMBRE', '')} | {r.get('ESTADO', '')} | Ent: {r.get('FECHA HORA ENTRADA', '')} | {formato_pesos(r['MONTO_NUM'])}": r["FILA_SHEET"]
            for _, r in df_ed.iterrows()
        }
        sel_label = st.selectbox("Selecciona el registro:", list(opciones.keys()))
        fila_num = opciones[sel_label]
        reg = df_cam[df_cam["FILA_SHEET"] == fila_num].iloc[0]

        estados_base = ["PAGADO", "ADENTRO", "VOLVERA"]
        estado_actual_reg = str(reg.get("ESTADO", "")).strip().upper()
        if estado_actual_reg and estado_actual_reg not in estados_base:
            estados_base.append(estado_actual_reg)
        idx_est = estados_base.index(estado_actual_reg) if estado_actual_reg in estados_base else 0

        with st.form("form_editar_camion"):
            c1, c2 = st.columns(2)
            nuevo_monto = c1.number_input("Total cobrado ($)", min_value=0, step=1000, value=int(reg["MONTO_NUM"]))
            nuevo_estado = c2.selectbox("Estado", estados_base, index=idx_est)

            c3, c4 = st.columns(2)
            nueva_entrada = c3.text_input("Fecha Hora Entrada", value=str(reg.get("FECHA HORA ENTRADA", "")))
            nueva_salida = c4.text_input("Fecha Hora Salida", value=str(reg.get("FECHA HORA SALIDA", "")))

            if st.form_submit_button("Guardar cambios", type="primary"):
                sh = conectar_sheets(SHEET_ID)
                ws = obtener_hoja_camiones(sh)
                headers = [h.strip() for h in ws.row_values(1)]

                actualizaciones = {
                    "TOTAL COBRADO": int(nuevo_monto),
                    "ESTADO": nuevo_estado,
                    "FECHA HORA ENTRADA": nueva_entrada.strip(),
                    "FECHA HORA SALIDA": nueva_salida.strip()
                }
                for col_name, val in actualizaciones.items():
                    if col_name in headers:
                        ws.update_cell(fila_num, headers.index(col_name) + 1, val)

                st.cache_data.clear()
                st.success("Registro actualizado en Google Sheets.")
                st.rerun()

        st.divider()
        confirmar_del = st.checkbox(f"Confirmar eliminacion permanente de la fila {fila_num} ({reg.get('PATENTE', '')})")
        if st.button("Eliminar registro", disabled=not confirmar_del):
            sh = conectar_sheets(SHEET_ID)
            ws = obtener_hoja_camiones(sh)
            ws.delete_rows(fila_num)
            st.cache_data.clear()
            st.success("Registro eliminado.")
            st.rerun()
    else:
        st.info("No se encontraron registros para esa busqueda.")

# 5. PENDIENTES POR MES (CON MARCADO DIRECTO A PAGADO)
with t_pendientes:
    st.subheader("Control de pendientes por mes (Adentro y Volvera)")
    st.caption("Marca la casilla de uno o varios camiones y presiona Confirmar PAGADO para cerrarlos en Google Sheets y quitarlos de AppSheet sin modificar el monto cobrado.")

    mask_pend = (df_cam["ESTADO_NORM"] == "ADENTRO") | (df_cam["ESTADO_NORM"].str.contains("VOLVERA", na=False))
    df_pend = df_cam[mask_pend].copy()

    if not df_pend.empty:
        hoy_dt = pd.Timestamp(ahora_chile().date())
        df_pend["DIAS"] = (hoy_dt - df_pend["FECHA HORA ENTRADA_DT"].dt.normalize()).dt.days
        df_pend["DIAS_TXT"] = df_pend["DIAS"].apply(lambda d: f"{int(d)} dias" if pd.notna(d) and d >= 0 else "-")

        cant_ad = (df_pend["ESTADO_NORM"] == "ADENTRO").sum()
        cant_vo = df_pend["ESTADO_NORM"].str.contains("VOLVERA", na=False).sum()

        pm1, pm2, pm3 = st.columns(3)
        pm1.metric("Total sin cerrar", len(df_pend))
        pm2.metric("En estado ADENTRO", int(cant_ad))
        pm3.metric("En estado VOLVERA", int(cant_vo))

        col_fp1, col_fp2 = st.columns([2, 1])
        filtro_est_p = col_fp1.radio(
            "Filtrar vista:",
            ["Todos (Adentro y Volvera)", "Solo ADENTRO", "Solo VOLVERA"],
            horizontal=True
        )
        expandir_todos = col_fp2.checkbox("Expandir todos los meses", value=False)

        if filtro_est_p == "Solo ADENTRO":
            df_pend = df_pend[df_pend["ESTADO_NORM"] == "ADENTRO"]
        elif filtro_est_p == "Solo VOLVERA":
            df_pend = df_pend[df_pend["ESTADO_NORM"].str.contains("VOLVERA", na=False)]

        if not df_pend.empty:
            df_con_fecha = df_pend[df_pend["FECHA HORA ENTRADA_DT"].notna()].copy()
            df_sin_fecha = df_pend[df_pend["FECHA HORA ENTRADA_DT"].isna()].copy()

            mes_actual_clave = (ahora_chile().year, ahora_chile().month)

            if not df_con_fecha.empty:
                df_con_fecha["ANIO"] = df_con_fecha["FECHA HORA ENTRADA_DT"].dt.year
                df_con_fecha["MES"] = df_con_fecha["FECHA HORA ENTRADA_DT"].dt.month
                df_con_fecha = df_con_fecha.sort_values(by="FECHA HORA ENTRADA_DT", ascending=True)

                meses_ordenados = sorted(df_con_fecha[["ANIO", "MES"]].drop_duplicates().itertuples(index=False, name=None))

                st.divider()
                for anio, mes in meses_ordenados:
                    df_mes = df_con_fecha[(df_con_fecha["ANIO"] == anio) & (df_con_fecha["MES"] == mes)].copy()
                    n_ad = (df_mes["ESTADO_NORM"] == "ADENTRO").sum()
                    n_vo = df_mes["ESTADO_NORM"].str.contains("VOLVERA", na=False).sum()
                    nombre_mes = f"{MESES_ES.get(mes, mes)} {anio}"
                    etiqueta_mes = f"{nombre_mes}  |  {len(df_mes)} pendientes  ({n_ad} Adentro, {n_vo} Volvera)"

                    abrir = expandir_todos or ((anio, mes) < mes_actual_clave)

                    with st.expander(etiqueta_mes, expanded=abrir):
                        df_mes_ver = df_mes.rename(columns={"FILA_SHEET": "FILA", "DIAS_TXT": "ANTIGUEDAD"})
                        cols_p = [c for c in ["FILA", "PATENTE", "NOMBRE", "TELEFONO", "FECHA HORA ENTRADA", "ANTIGUEDAD", "ESTADO"] if c in df_mes_ver.columns]
                        df_mes_edit = df_mes_ver[cols_p].copy()
                        df_mes_edit.insert(0, "MARCAR", False)

                        editado = st.data_editor(
                            df_mes_edit,
                            hide_index=True,
                            use_container_width=True,
                            disabled=cols_p,
                            column_config={
                                "MARCAR": st.column_config.CheckboxColumn("Pagado", default=False)
                            },
                            key=f"ed_pend_{anio}_{mes}"
                        )

                        seleccionados = editado[editado["MARCAR"] == True]
                        cant_sel = len(seleccionados)
                        if st.button(
                            f"Confirmar PAGADO ({cant_sel})" if cant_sel > 0 else "Confirmar PAGADO",
                            key=f"btn_pend_{anio}_{mes}",
                            type="primary",
                            disabled=(cant_sel == 0)
                        ):
                            filas_a_cerrar = seleccionados["FILA"].tolist()
                            marcar_filas_como_pagado(filas_a_cerrar)
                            st.cache_data.clear()
                            st.rerun()

            if not df_sin_fecha.empty:
                with st.expander(f"Sin fecha de entrada valida  |  {len(df_sin_fecha)} pendientes", expanded=True):
                    df_sf_ver = df_sin_fecha.rename(columns={"FILA_SHEET": "FILA"})
                    cols_sf = [c for c in ["FILA", "PATENTE", "NOMBRE", "TELEFONO", "FECHA HORA ENTRADA", "ESTADO"] if c in df_sf_ver.columns]
                    df_sf_edit = df_sf_ver[cols_sf].copy()
                    df_sf_edit.insert(0, "MARCAR", False)

                    editado_sf = st.data_editor(
                        df_sf_edit,
                        hide_index=True,
                        use_container_width=True,
                        disabled=cols_sf,
                        column_config={
                            "MARCAR": st.column_config.CheckboxColumn("Pagado", default=False)
                        },
                        key="ed_pend_sin_fecha"
                    )

                    sel_sf = editado_sf[editado_sf["MARCAR"] == True]
                    cant_sf = len(sel_sf)
                    if st.button(
                        f"Confirmar PAGADO ({cant_sf})" if cant_sf > 0 else "Confirmar PAGADO",
                        key="btn_pend_sin_fecha",
                        type="primary",
                        disabled=(cant_sf == 0)
                    ):
                        marcar_filas_como_pagado(sel_sf["FILA"].tolist())
                        st.cache_data.clear()
                        st.rerun()
        else:
            st.info("No hay registros pendientes para el estado seleccionado.")
    else:
        st.success("No hay camiones pendientes en estado ADENTRO ni VOLVERA.")

# 6. BUSCADOR UNIVERSAL
with t_univ:
    st.subheader("Buscador universal en todo el historial")
    q_univ = st.text_input("Buscar patente, nombre o telefono en todo Google Sheets:", key="busq_univ").strip().upper()

    if q_univ:
        mask_u = (
            df_cam["PATENTE"].str.contains(q_univ, na=False) |
            df_cam["NOMBRE"].str.upper().str.contains(q_univ, na=False) |
            df_cam["TELEFONO"].astype(str).str.contains(q_univ, na=False)
        )
        res_u = df_cam[mask_u].copy()

        if not res_u.empty:
            prioridad = {"ADENTRO": 0, "VOLVERA": 1, "VOLVERAN": 1, "PAGADO": 2}
            res_u["ORDEN_EST"] = res_u["ESTADO_NORM"].map(lambda x: prioridad.get(x, 3))
            res_u = res_u.sort_values(by=["ORDEN_EST", "FILA_SHEET"], ascending=[True, False])

            df_u_adentro = res_u[res_u["ESTADO_NORM"] == "ADENTRO"]
            df_u_volvera = res_u[res_u["ESTADO_NORM"].str.contains("VOLVERA", na=False)]
            df_u_pagado = res_u[res_u["ESTADO_NORM"] == "PAGADO"]

            estado_actual = "ADENTRO" if not df_u_adentro.empty else "FUERA"

            u1, u2, u3, u4, u5 = st.columns(5)
            u1.metric("Estado actual", estado_actual)
            u2.metric("Total visitas", len(res_u))
            u3.metric("Adentro", len(df_u_adentro))
            u4.metric("Volvera", len(df_u_volvera), formato_pesos(df_u_volvera["MONTO_NUM"].sum()), delta_color="off")
            u5.metric("Pagado", len(df_u_pagado), formato_pesos(df_u_pagado["MONTO_NUM"].sum()), delta_color="off")

            if not df_u_adentro.empty:
                st.warning("Registro activo actualmente ADENTRO del garage:")
                st.dataframe(df_u_adentro[cols_completas_cam], use_container_width=True, hide_index=True)

            sub_u1, sub_u2, sub_u3, sub_u4 = st.tabs([
                f"Todos ({len(res_u)})",
                f"Adentro ({len(df_u_adentro)})",
                f"Volvera ({len(df_u_volvera)})",
                f"Pagado ({len(df_u_pagado)})"
            ])

            with sub_u1:
                st.dataframe(res_u[cols_completas_cam], use_container_width=True, hide_index=True)

            with sub_u2:
                if not df_u_adentro.empty:
                    st.dataframe(df_u_adentro[cols_completas_cam], use_container_width=True, hide_index=True)
                else:
                    st.caption("Sin registros en estado ADENTRO.")

            with sub_u3:
                if not df_u_volvera.empty:
                    st.dataframe(df_u_volvera[cols_completas_cam], use_container_width=True, hide_index=True)
                else:
                    st.caption("Sin registros en estado VOLVERA.")

            with sub_u4:
                if not df_u_pagado.empty:
                    st.dataframe(df_u_pagado[cols_completas_cam], use_container_width=True, hide_index=True)
                else:
                    st.caption("Sin registros en estado PAGADO.")
        else:
            st.info("No se encontraron registros historicos para esa busqueda.")
