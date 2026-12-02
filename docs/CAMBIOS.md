# Historial de cambios

## 2 de diciembre de 2026

- **Resumen de la mañana (Telegram)**: espera a tener la noche entera (al menos 20 minutos despierto después de
  levantarte). Si una descarga se cortaba a mitad, salía con la noche partida (4 h 40 min en lugar de casi 7 h). Si
  alguna vez sale corto, llega una corrección con la noche completa.
- **Estudiar o estar con el móvil en la cama ya no cuenta como sueño**: el pulso puede ser tan bajo como en una siesta,
  pero la muñeca se mueve casi cada minuto. La noche se recorta por los bordes que no están mayoritariamente quietos,
  se parte por los ratos largos de movimiento continuo (salvo un despertar en la cama con sueño real a los dos lados)
  y una siesta tiene que ser claramente quieta. La noche del 2/12 pasa de 00:29–12:44 (11 h 15 min) a 01:08–08:13.

## 1 de diciembre de 2026

- **Batería**: solo se guarda al pulsar «Leer ahora». Los eventos de batería de la pulsera mezclaban el nivel de la
  batería externa y llenaban el gráfico de saltos (hasta 0 %) y hacían creer que gastaba el doble: con tus lecturas
  directas sale ~20 %/día y unos 5 días por carga.
- **Recuperación provisional**: con pocas noches ya tiene en cuenta lo que dicen las primeras (una bajada clara de
  VFC no queda tapada por un valor de población alto) y se marca como estimación (menos de 4 noches) o provisional
  (menos de 14).
- **Calorías** más realistas en actividad suave y larga (caminar, trabajo de pie): la fórmula de ejercicio entra
  poco a poco entre el 20 % y el 60 % de la reserva cardiaca en lugar de aplicarse entera.
- **Quitar una siesta**: en la siesta, «No era una siesta (solo estaba tumbado)». Deja de contar como siesta y de
  restar a la necesidad de sueño, ese rato cuenta como despierto en reposo, y se puede deshacer («Era una siesta»).
- **Diario**: contador de **cañas / cervezas** aparte de las copas; «cafeína después de las 17:00» (antes 14:00);
  **hora de comida y hora de cena** con selector de hora en lugar de «Cena copiosa o tarde». El impacto y «Qué influye
  en ti» comparan los días en que comes o cenas más tarde que tu hora mediana con los demás. En Mente, **Día de
  estudio** (más de 6 h).
- **Golf** como deporte (sesión en directo, marcar entreno, importación de Strava) y los minutos de cualquier entreno
  grabado, marcado o importado ya no cuentan como estrés (en el golf, quieto antes de golpear con el pulso alto de
  caminar parecía estrés).
- **Sincronización**: la pantalla se redibuja como mucho cada 400 ms durante la descarga (antes varias veces por
  bloque, en el mismo hilo que recibe el Bluetooth) y Pulsera muestra en qué se va el tiempo de cada bloque.

## 27 de noviembre de 2026

- **Sincronización automática**: al conectar, al volver a Bluefy si la pulsera sigue conectada y cada 10 minutos
  mientras la app está abierta (descargas cortas en lugar de una larga por la mañana). Se puede desactivar en Pulsera;
  nunca durante una sesión en directo.
- **Modo banda de pecho**: la pulsera emite tu FC como un sensor Bluetooth estándar (Strava, Zwift, gimnasio, Garmin…)
  durante 1, 2 o 4 horas o hasta que lo quites, aunque Pulso esté cerrado; aviso en Inicio mientras está activo y se
  apaga solo en la siguiente conexión si la hora de fin pasó con Bluefy cerrado.
- **Comparar**: dos periodos lado a lado (con «mejor» o «peor» solo cuando la diferencia es clara frente a tu variación
  diaria) y **qué influye en ti**: entrenar fuerte o tarde, acostarte después de las 00:30, dormir menos de 7 h,
  siestas, estrés y cada hábito del diario frente a la recuperación, la VFC, la FC en reposo y el sueño.
- **Copia de seguridad completa** en .zip (base de datos sin claves, muestras y bloques en crudo, con instrucciones para
  restaurar) y la fecha de la última copia descargada.
- Fuera la conexión con la API de Strava (importación cada hora y subida de sesiones): Strava entra solo con su
  exportación en .zip. Las claves de Strava guardadas se borran al arrancar.
- **Tests automáticos en GitHub** (servidor en Python, protocolo de la pulsera y motor Swift en Linux).
- Guardar un entreno marcado ya no falla si aún no hay datos de la pulsera de ese rato.

## 26 de noviembre de 2026

- **Importar la exportación de Strava** (el .zip de strava.com › Ajustes › Mi cuenta): cada actividad con su ruta GPS,
  frecuencia cardiaca del reloj (archivos FIT y GPX), esfuerzo y zonas calculados como los de la pulsera, distancia,
  desnivel y calorías. Del .zip solo se leen las actividades. Se puede volver a subir: solo añade lo nuevo.
- **Historial de entrenos** pensado para el móvil: por meses, con deporte, distancia, pulso y esfuerzo, y cargando
  por tandas (años de Strong y Strava). Al tocar una sesión se abre su detalle.
- Las sesiones sin pulsera muestran la gráfica de pulso del archivo del reloj.
- **Se acabó la «Actividad detectada»**: la pulsera ya no crea entrenos ni avisa por su cuenta; las que había se borran.
  Ahora los entrenos son solo los que grabas, importas o **marcas** («Marcar entreno»: deporte, día y horas; el pulso,
  el esfuerzo y las zonas salen de la pulsera).

## 25 de noviembre de 2026

- **Nuevo diseño**: tema azul marino (con claro y automático) y pestañas Inicio · Salud · Sueño · Entreno · Bienestar.
  Inicio con anillos, «De un vistazo», «Plan de hoy» y observaciones; Salud con tendencias, VO₂máx estimado, explorador
  y constantes; detalle de cada dato con tu rango normal y datos para curiosos.
- **Entreno**: sesiones en directo con FC, zonas, esfuerzo, calorías y ruta GPS (distancia, ritmo, exportación GPX).
- **Bienestar**: estrés, respiración guiada, medición de VFC, hábitos, medidas y despertador semanal.
- **Pulsera**: la hora se pone con el formato de la app oficial (sin hora válida la pulsera no graba nada); la
  frecuencia cardiaca se lee bien en los registros de 104 bytes de los firmwares MAXIM 41.17 / NORDIC 17.2, y lo ya
  descargado se corrige solo a partir de los bloques en crudo; registros sin FC (versión 25) aparte.
- **Siestas** de tarde-noche bien contadas; el inicio de la noche ya no cuenta como siesta.
- **Sueño al estilo de la app Salud**: periodos D · S · M · 6M · A, hipnograma, noches por fases, puntuación,
  constantes nocturnas, la noche en detalle, cuándo duermes mejor, regularidad (SRI), jet lag social y cronotipo.
- Páginas de detalle por métrica, explorador por categorías y kit de gráficas SVG táctil.
- Despertador: ver a qué hora está programado y cómo pararlo.
- Copia en crudo de cada bloque de historial (en el móvil y en el servidor) antes de confirmarlo a la pulsera.
- Reconexión sin bloqueos al volver a Bluefy; la web nunca mezcla módulos viejos y nuevos tras actualizar.
- Informe semanal de Telegram con tu mejor hora para acostarte y tu regularidad.

## 24 de noviembre de 2026

- **Versión web autoalojada**: servidor Docker (FastAPI + motor Swift), web para Bluefy y escritorio, Telegram,
  Strava, Strong, informes semanales, copias de seguridad y despliegue con Tailscale.
- Estilo inspirado en la app Salud, envío de datos a Salud con un Atajo y barra de progreso de la sincronización.
- Batería con estimación de autonomía y de carga.
- Pulsera de segunda mano: descartar los datos del dueño anterior.
- Strong: Atajo de iOS «Enviar a Pulso».
- `GET /api/health` público para los healthchecks aunque se restrinja el acceso por usuario de Tailscale.
- **Primera versión**: app de iPhone en SwiftUI con el núcleo `WhoopKit` (protocolo, análisis, planes de entreno).
