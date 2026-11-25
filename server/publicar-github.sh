#!/usr/bin/env bash
# Publica en el repositorio público (pulsoAbierto) los commits nuevos de este repositorio privado.
#
# Cada commit nuevo se reproduce allí con la misma fecha y descripción, pero:
#   - sin los archivos privados (PRIVADOS, abajo),
#   - con los datos del servidor propio sustituidos por ejemplos (REEMPLAZOS),
#   - a nombre de la cuenta pública de GitHub (sin el correo personal).
# Antes de subir nada comprueba que no queda ningún dato privado; si queda alguno, no sube.
#
# Uso (como el usuario dueño del repositorio, no como root):  bash server/publicar-github.sh
# Lo llama `actualizar-pulso`. Configuración opcional en server/publicar-github.conf.
set -euo pipefail

PRIV="$(cd "$(dirname "$0")/.." && pwd)"
PUB="${PULSO_PUBLICO:-$(dirname "$PRIV")/pulsoAbierto}"
AUTOR="${PULSO_AUTOR:-glezpedro}"
CORREO="${PULSO_CORREO:-glezpedro@users.noreply.github.com}"
RAMA="${PULSO_RAMA:-main}"
PRIVADOS=(docs/CONTEXTO_SERVIDOR.md server/publicar-github.conf)
# patrón → sustituto (sed, separador #). Lo privado concreto vive en publicar-github.conf (que no se publica).
REEMPLAZOS=()
PROHIBIDO=''        # expresión regular de lo que nunca debe publicarse (se define en publicar-github.conf)
[[ -f "$PRIV/server/publicar-github.conf" ]] && source "$PRIV/server/publicar-github.conf"

ESTADO="$PUB/.git/pulso-publicado"   # último commit privado ya publicado

die() { echo "✗ $*" >&2; exit 1; }
[[ -d "$PUB/.git" ]] || die "No encuentro el repositorio público en $PUB"
[[ -f "$ESTADO" ]] || die "Falta $ESTADO (el último commit privado publicado). Créalo con: git -C \"$PRIV\" rev-parse HEAD > \"$ESTADO\""
ULTIMO="$(cat "$ESTADO")"
git -C "$PRIV" cat-file -e "$ULTIMO^{commit}" 2>/dev/null || die "El commit $ULTIMO no está en $PRIV"
[[ -z "$(git -C "$PUB" status --porcelain)" ]] || die "El repositorio público tiene cambios sin guardar: revísalo antes."

limpiar_arbol() {   # $1 = carpeta: quita privados y sustituye los datos del servidor propio
  local d="$1" f
  for f in "${PRIVADOS[@]}"; do rm -f "$d/$f"; done
  [[ ${#REEMPLAZOS[@]} -eq 0 ]] && return 0
  local expr=()
  for r in "${REEMPLAZOS[@]}"; do expr+=(-e "s#${r}#g"); done
  local pat
  pat="$(printf '%s\n' "${REEMPLAZOS[@]}" | sed 's/#.*//' | paste -sd'|')"
  { grep -rIlE --exclude-dir=.git "$pat" "$d" 2>/dev/null || true; } | while IFS= read -r f; do sed -i "${expr[@]}" "$f"; done
}
limpiar_texto() {   # stdin → stdout
  if [[ ${#REEMPLAZOS[@]} -eq 0 ]]; then cat; return; fi
  local expr=()
  for r in "${REEMPLAZOS[@]}"; do expr+=(-e "s#${r}#g"); done
  sed "${expr[@]}"
}

INICIO="$(git -C "$PUB" rev-parse HEAD)"   # para deshacer si algo no pasa la comprobación
NUEVOS=($(git -C "$PRIV" rev-list --reverse "$ULTIMO..HEAD"))
if [[ ${#NUEVOS[@]} -eq 0 ]]; then
  echo "→ GitHub: no hay commits nuevos que publicar."
else
  echo "→ GitHub: publicando ${#NUEVOS[@]} commit(s) nuevo(s)…"
  TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
  for c in "${NUEVOS[@]}"; do
    rm -rf "$TMP/arbol"; mkdir -p "$TMP/arbol"
    git -C "$PRIV" archive "$c" | tar -x -C "$TMP/arbol"
    limpiar_arbol "$TMP/arbol"
    rsync -a --delete --exclude .git "$TMP/arbol/" "$PUB/"
    git -C "$PUB" add -A
    if git -C "$PUB" diff --cached --quiet; then
      echo "   · $(git -C "$PRIV" log -1 --format=%s "$c") (solo archivos privados: se omite)"
    else
      fecha_a="$(git -C "$PRIV" log -1 --format=%aI "$c")"; fecha_c="$(git -C "$PRIV" log -1 --format=%cI "$c")"
      git -C "$PRIV" log -1 --format=%B "$c" | limpiar_texto > "$TMP/msg"
      GIT_AUTHOR_NAME="$AUTOR" GIT_AUTHOR_EMAIL="$CORREO" GIT_AUTHOR_DATE="$fecha_a" \
      GIT_COMMITTER_NAME="$AUTOR" GIT_COMMITTER_EMAIL="$CORREO" GIT_COMMITTER_DATE="$fecha_c" \
        git -C "$PUB" commit -q -F "$TMP/msg"
      echo "   ✓ $(head -1 "$TMP/msg")"
    fi
    echo "$c" > "$ESTADO"
  done
fi

# Comprobación final: ningún dato privado en el árbol público ni en los mensajes por subir
partes=()
[[ -n "$PROHIBIDO" ]] && partes+=("$PROHIBIDO")
for r in "${REEMPLAZOS[@]}"; do partes+=("${r%%#*}"); done
patrones="$(IFS='|'; echo "${partes[*]:-}")"
[[ -n "$patrones" ]] || patrones='a^'      # nada que buscar: patrón que nunca coincide
rechazar() {   # deshace los commits preparados en esta ejecución para que nada privado quede en la historia
  git -C "$PUB" reset -q --hard "$INICIO"
  echo "$ULTIMO" > "$ESTADO"
  die "$1 NO se sube nada; el repositorio público queda como estaba. Corrige el commit privado (o añade el dato a REEMPLAZOS en server/publicar-github.conf) y vuelve a ejecutar."
}
for c in $(git -C "$PUB" rev-list "$INICIO..HEAD"); do   # cada commit nuevo, no solo el resultado final
  if git -C "$PUB" grep -qIE "$patrones" "$c" -- 2>/dev/null; then
    git -C "$PUB" grep -nIE "$patrones" "$c" -- | head -5 >&2
    rechazar "Hay datos privados en «$(git -C "$PUB" log -1 --format=%s "$c")»."
  fi
  git -C "$PUB" log -1 --format='%an %ae %B' "$c" | grep -qE "$patrones" && rechazar "Hay datos privados en el mensaje de «$(git -C "$PUB" log -1 --format=%s "$c")»."
  for f in "${PRIVADOS[@]}"; do
    git -C "$PUB" cat-file -e "$c:$f" 2>/dev/null && rechazar "El archivo privado $f aparece en «$(git -C "$PUB" log -1 --format=%s "$c")»."
  done
done

# Subir (con un terminal, git puede pedir el token la primera vez; se guarda con credential.helper store)
if [[ -t 0 ]]; then export GIT_TERMINAL_PROMPT=1; else export GIT_TERMINAL_PROMPT=0; fi
if git -C "$PUB" push -q origin "$RAMA" 2>"$PUB/.git/pulso-push.log"; then
  echo "✓ GitHub actualizado: $(git -C "$PUB" log -1 --format='%h %s')"
else
  sed 's/^/   /' "$PUB/.git/pulso-push.log" >&2
  die "No se pudo subir a GitHub (los commits quedan preparados y se subirán la próxima vez). Si pide credenciales: cd \"$PUB\" && git push"
fi
