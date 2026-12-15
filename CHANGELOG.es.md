# Novedades

## 1.1.8

- En la vista de letras, la × quita una canción de las siguientes en la cola sin modificar la playlist. En «Copiar enlace», Spotify y Tidal quedan alineados con sus iconos.

## 1.1.7

- El modo aleatorio cambia el orden dentro de cada álbum, reparte los artistas por la cola y deja para más tarde las canciones escuchadas hace poco. Cada pista aparece una sola vez por vuelta. El reproductor del móvil recuerda las pistas escuchadas en ese dispositivo.
- Alinea el corazón de favoritos en las tarjetas de discos. Quita el acceso directo a la papelera de la cola normal y la de Letras para evitar borrar archivos por accidente. En Windows, usa WebView2 y reduce el trabajo de renderizado de las letras a pantalla completa y el visualizador en pantallas de alta densidad.

## 1.1.3

- Importa listas M3U y M3U8 desde el menú + junto a tus playlists (o soltando el archivo en la ventana) y consulta qué canciones se encontraron en tu biblioteca. Guarda cualquier playlist como M3U8 o M3U desde su menú Exportar en el PC o desde su menú de compartir en el teléfono.
- Evita que el sistema se suspenda durante la reproducción en Linux y Windows. Elige si cerrar la ventana la oculta en la bandeja y si el reproductor se inicia minimizado.
- Cambia el zoom de la interfaz con Ctrl +, Ctrl − y Ctrl 0. Ajusta el volumen con la rueda del ratón y cambia el paso desde Ajustes.
- Retrocede o avanza un intervalo configurable con atajos de teclado o con los botones opcionales de reproducción.
- Aplica un fundido breve al pausar o reanudar en los dispositivos compatibles. La reproducción bit-perfect omite el fundido.
- Vacía la cola desde su panel y conserva la canción actual.
- Si falla la actualización en línea de un artista, se conserva la descripción guardada en vez de cambiarla por una vacía, y los artistas sin descripción se vuelven a intentar al día siguiente.
- El reproductor se identifica ante MusicBrainz con la página del proyecto, para que limite menos las búsquedas de artistas.
- El botón Reiniciar del aviso de actualización ya funciona: en Linux se ignoraba cuando la dirección de la página tenía una sección (#home), y en Windows no existía. El mismo arreglo hace que los controles multimedia de Linux vuelvan a recibir la canción actual.
- La portada sale en la pantalla de bloqueo del iPhone y en el reproductor del sistema: ahora se entrega como imagen incrustada, porque el sistema no podía cargar el enlace protegido de la portada.
- Al abrir Inicio justo después de arrancar, se espera a los mixes que ya se están calculando en vez de calcularlos dos veces.

## 1.1.2

- Evita errores del servidor al reproducir una canción si el archivo desaparece durante la carga.
- El navegador del teléfono puede consultar los datos del audio y sus rangos de bytes antes de descargar la canción.
- Los archivos con sonido envolvente se reproducen en estéreo al usar la calidad comprimida en el teléfono.
- Se actualiza la copia comprimida del teléfono al reemplazar el archivo original, incluso si ocurre en el mismo segundo.
- Si el teléfono no puede reproducir el original, prueba con una copia AAC y avisa si la reproducción sigue fallando.
- Pasa a la siguiente canción cuando termina la copia comprimida, aunque dure menos de lo que indica la biblioteca.
- Encuentra archivos de audio reproducibles aunque su extensión no coincida con su contenido.
- Corrige los saltos de posición en los MP3 de tasa variable que mostraban una duración incorrecta, incluso si ya estaban en la biblioteca.
- Si la posición guardada quedó después del final de una canción en streaming, el teléfono vuelve a reproducirla desde el principio.
- El teléfono recibe el tipo de audio correcto aunque la extensión del archivo sea incorrecta.
- Si al continuar en el PC no se puede abrir la canción, la siguiente empieza desde el principio.
- Si falla el motor de audio del PC, puedes retomar la cola desde la última posición al pulsar reproducir.
- Una reproducción solo cuenta cuando de verdad escuchaste la mitad de la canción o cuatro minutos, así que reiniciar, pasar la música a otro dispositivo o saltar ya no inflan el contador.
- La descripción del artista sale en el idioma de la app y, si no existe en ese idioma, en el otro.
- Inicio carga al instante: el historial de escucha tiene índices y los mixes se recalculan en segundo plano en vez de bloquear la página.
- La página del teléfono usa el mismo botón y panel de velocidad que el reproductor de escritorio, al lado del botón de dispositivos y con un panel más pequeño.
- Los avisos del teléfono salen como tarjetas debajo de la barra de estado, en vez de franjas tapadas por ella, y el aviso de actualización ya no vuelve a salir después de cerrarlo.

## 1.1.1

- Arreglado el asistente de playlists, que devolvía canciones sin relación: ahora entiende peticiones en español e inglés, géneros y sus variantes regionales, épocas («viejo», «de los 90»), estados de ánimo, actividades y exclusiones («sin trap»).
- Las peticiones del tipo «algo como X» ahora buscan artistas de la misma escena en vez de solo X, y las del tipo «lo más bailable» eligen lo más extremo de tu biblioteca.
- Revisa lo que entendió el asistente como filtros que puedes quitar, genera otra lista o cambia una sola canción antes de guardar.
- Si tu biblioteca no tiene canciones de un género, el asistente te lo dice en vez de rellenar la lista con canciones que no tienen nada que ver.
- «Novedades» ahora está en el menú del perfil de la página del teléfono, para que la campana ya no tape la barra superior.
- El botón de velocidad ahora está alineado con los demás iconos de la barra del reproductor.

## 1.1.0

- Ajusta la velocidad de reproducción de 0,50× a 2,00× sin cambiar el tono, en el PC y en el teléfono.
- Elige la salida de audio en Ajustes. Si se desconecta, la reproducción vuelve a la salida automática.
- Elige cuándo empieza el Auto-DJ a añadir canciones parecidas y cuántas añade.
- Usa los controles multimedia del escritorio de Linux y ve los datos de la canción mediante MPRIS.
- Cambia los atajos de teclado de la ventana para reproducir, volumen, velocidad, la cola y las letras.
- Activa la normalización dinámica, el sonido en mono o el balance estéreo. La reproducción bit-perfect no aplica estos efectos.
- Activa la forma de onda en la barra de progreso del PC. Se calcula la primera vez y se guarda.
- Abre la campana en el PC o en el teléfono para leer las novedades de cada versión. Un punto marca las que aún no has visto.
- Las instancias de prueba ya no tocan el túnel de Cloudflare, el enlace público para escuchar se guarda en Linux, las portadas siguen cargando al desplazarte rápido y aparece un aviso para reiniciar cuando se instala una versión nueva.

## 1.0.4

- Se muestra la imagen de reserva habitual en vez de una imagen rota cuando una portada no carga.

## 1.0.3

- La portada de las letras se actualiza al momento al cambiar de canción, en el PC y en el móvil.
- Arreglado el botón de información de la canción, que no hacía nada con las letras abiertas en el PC: ahora sale de las letras y muestra la información de la canción.
- Arregladas las fotos de artista que faltaban (imágenes rotas en los mixes diarios) y la carga lenta de portadas: la limpieza de la caché de portadas ya no borra las que se siguen usando, y las fotos de artista que faltan se vuelven a descargar.
- Se muestra la imagen de reserva habitual en vez de una imagen rota cuando una portada no carga.

## 1.0.2

- Arreglada la biblioteca que no mostraba canciones en Windows tras un escaneo correcto: las carpetas ahora coinciden con las rutas de Windows sin importar el separador, las mayúsculas de la letra de unidad ni la barra final.
- El descargador opcional arranca solo en Windows, sin ventana, guarda su registro en `%LOCALAPPDATA%\AudioForge Player\logs\downloader.log` y se cierra al cerrar el reproductor.
- Si el descargador no puede arrancar, se muestra dónde está su registro en vez de un mensaje genérico.
- El instalador del descargador para Windows funciona sin un acceso directo aparte.

## 1.0.1

- Arreglado el arranque en Windows: el Python incluido no encontraba los módulos del reproductor, así que el servidor se cerraba al abrir sin ningún mensaje.
- Se guarda un registro de arranque en `%LOCALAPPDATA%\AudioForge Player\logs\startup.log` y, si el reproductor no puede arrancar, se muestra un aviso con su ruta.
- Si falta Edge WebView2 o la ventana falla, la interfaz se abre en el navegador predeterminado con un icono en la bandeja del sistema.
- Nuevo `AudioForge Player (debug).cmd`, que abre el reproductor en una consola.
- `install.cmd` desbloquea los archivos descargados, detecta si se ejecuta desde dentro del zip, se comprueba a sí mismo e informa de cada paso.

## 1.0.0

- Actualizaciones firmadas desde las versiones de GitHub, con aviso, preparación automática y opción para desactivarlas. Sin una clave pública configurada, el reproductor solo avisa de las versiones nuevas.
- Las actualizaciones se aplican al reiniciar y, si la nueva versión no arranca, se vuelve a la anterior.
- El servidor se dividió en módulos más pequeños (ver `player/README.md`).
- Comprobación local de dependencias con reparación guiada, y el navegador como alternativa cuando la ventana nativa no puede abrirse.
- Extensiones locales cargadas desde la carpeta de datos.
- Identificación de los discos de música, para que la biblioteca siga funcionando cuando un disco se vuelve a conectar en otro punto de montaje.
- Vídeos musicales oficiales, fuentes de letras, traducción y romanización, resumen de escucha y los mixes de Descubrir.
- Se usan las carpetas de datos y caché del sistema, las cachés desechables tienen un límite y los registros rotan.
- Arreglados elementos ocultos que seguían viéndose, el idioma por defecto de la traducción de letras, los grupos de Descubrir con bibliotecas pequeñas y la etiqueta de álbum incompleto.
## 1.1.5

- En Linux, minimiza, maximiza, restaura y cierra el reproductor con los mismos botones integrados que en Windows. Arrastra el borde superior para mover la ventana.
- Abre el minirreproductor de Linux desde la barra de reproducción y vuelve al tamaño anterior de la ventana al salir.
- Las vistas grandes muestran la portada original incrustada cuando está disponible. Las listas siguen usando miniaturas.
- Los códigos QR para conectar el teléfono conservan el margen necesario al cambiar de tamaño.
- En Windows, la barra de reproducción incluye un acceso al minirreproductor. También se añadieron el espectro de audio WASAPI y el modo de memoria en reposo, y se corrigieron problemas de compatibilidad del portapapeles y del análisis.

## 1.1.3

- Importa listas M3U y M3U8 desde el menú + junto a tus playlists (o soltando el archivo en la ventana) y consulta qué canciones se encontraron en tu biblioteca. Guarda cualquier playlist como M3U8 o M3U desde su menú Exportar en el PC o desde su menú de compartir en el teléfono.
- Evita que el sistema se suspenda durante la reproducción en Linux y Windows. Elige si cerrar la ventana la oculta en la bandeja y si el reproductor se inicia minimizado.
- Cambia el zoom de la interfaz con Ctrl +, Ctrl − y Ctrl 0. Ajusta el volumen con la rueda del ratón y cambia el paso desde Ajustes.
- Retrocede o avanza un intervalo configurable con atajos de teclado o con los botones opcionales de reproducción.
- Aplica un fundido breve al pausar o reanudar en los dispositivos compatibles. La reproducción bit-perfect omite el fundido.
- Vacía la cola desde su panel y conserva la canción actual.
- Si falla la actualización en línea de un artista, se conserva la descripción guardada en vez de cambiarla por una vacía, y los artistas sin descripción se vuelven a intentar al día siguiente.
- El reproductor se identifica ante MusicBrainz con la página del proyecto, para que limite menos las búsquedas de artistas.
- El botón Reiniciar del aviso de actualización ya funciona: en Linux se ignoraba cuando la dirección de la página tenía una sección (#home), y en Windows no existía. El mismo arreglo hace que los controles multimedia de Linux vuelvan a recibir la canción actual.
- La portada sale en la pantalla de bloqueo del iPhone y en el reproductor del sistema: ahora se entrega como imagen incrustada, porque el sistema no podía cargar el enlace protegido de la portada.
- Al abrir Inicio justo después de arrancar, se espera a los mixes que ya se están calculando en vez de calcularlos dos veces.

## 1.1.2

- Evita errores del servidor al reproducir una canción si el archivo desaparece durante la carga.
- El navegador del teléfono puede consultar los datos del audio y sus rangos de bytes antes de descargar la canción.
- Los archivos con sonido envolvente se reproducen en estéreo al usar la calidad comprimida en el teléfono.
- Se actualiza la copia comprimida del teléfono al reemplazar el archivo original, incluso si ocurre en el mismo segundo.
- Si el teléfono no puede reproducir el original, prueba con una copia AAC y avisa si la reproducción sigue fallando.
- Pasa a la siguiente canción cuando termina la copia comprimida, aunque dure menos de lo que indica la biblioteca.
- Encuentra archivos de audio reproducibles aunque su extensión no coincida con su contenido.
- Corrige los saltos de posición en los MP3 de tasa variable que mostraban una duración incorrecta, incluso si ya estaban en la biblioteca.
- Si la posición guardada quedó después del final de una canción en streaming, el teléfono vuelve a reproducirla desde el principio.
- El teléfono recibe el tipo de audio correcto aunque la extensión del archivo sea incorrecta.
- Si al continuar en el PC no se puede abrir la canción, la siguiente empieza desde el principio.
- Si falla el motor de audio del PC, puedes retomar la cola desde la última posición al pulsar reproducir.
- Una reproducción solo cuenta cuando de verdad escuchaste la mitad de la canción o cuatro minutos, así que reiniciar, pasar la música a otro dispositivo o saltar ya no inflan el contador.
- La descripción del artista sale en el idioma de la app y, si no existe en ese idioma, en el otro.
- Inicio carga al instante: el historial de escucha tiene índices y los mixes se recalculan en segundo plano en vez de bloquear la página.
- La página del teléfono usa el mismo botón y panel de velocidad que el reproductor de escritorio, al lado del botón de dispositivos y con un panel más pequeño.
- Los avisos del teléfono salen como tarjetas debajo de la barra de estado, en vez de franjas tapadas por ella, y el aviso de actualización ya no vuelve a salir después de cerrarlo.

## 1.1.1

- Arreglado el asistente de playlists, que devolvía canciones sin relación: ahora entiende peticiones en español e inglés, géneros y sus variantes regionales, épocas («viejo», «de los 90»), estados de ánimo, actividades y exclusiones («sin trap»).
- Las peticiones del tipo «algo como X» ahora buscan artistas de la misma escena en vez de solo X, y las del tipo «lo más bailable» eligen lo más extremo de tu biblioteca.
- Revisa lo que entendió el asistente como filtros que puedes quitar, genera otra lista o cambia una sola canción antes de guardar.
- Si tu biblioteca no tiene canciones de un género, el asistente te lo dice en vez de rellenar la lista con canciones que no tienen nada que ver.
- «Novedades» ahora está en el menú del perfil de la página del teléfono, para que la campana ya no tape la barra superior.
- El botón de velocidad ahora está alineado con los demás iconos de la barra del reproductor.

## 1.1.0

- Ajusta la velocidad de reproducción de 0,50× a 2,00× sin cambiar el tono, en el PC y en el teléfono.
- Elige la salida de audio en Ajustes. Si se desconecta, la reproducción vuelve a la salida automática.
- Elige cuándo empieza el Auto-DJ a añadir canciones parecidas y cuántas añade.
- Usa los controles multimedia del escritorio de Linux y ve los datos de la canción mediante MPRIS.
- Cambia los atajos de teclado de la ventana para reproducir, volumen, velocidad, la cola y las letras.
- Activa la normalización dinámica, el sonido en mono o el balance estéreo. La reproducción bit-perfect no aplica estos efectos.
- Activa la forma de onda en la barra de progreso del PC. Se calcula la primera vez y se guarda.
- Abre la campana en el PC o en el teléfono para leer las novedades de cada versión. Un punto marca las que aún no has visto.
- Las instancias de prueba ya no tocan el túnel de Cloudflare, el enlace público para escuchar se guarda en Linux, las portadas siguen cargando al desplazarte rápido y aparece un aviso para reiniciar cuando se instala una versión nueva.

## 1.0.4

- Se muestra la imagen de reserva habitual en vez de una imagen rota cuando una portada no carga.

## 1.0.3

- La portada de las letras se actualiza al momento al cambiar de canción, en el PC y en el móvil.
- Arreglado el botón de información de la canción, que no hacía nada con las letras abiertas en el PC: ahora sale de las letras y muestra la información de la canción.
- Arregladas las fotos de artista que faltaban (imágenes rotas en los mixes diarios) y la carga lenta de portadas: la limpieza de la caché de portadas ya no borra las que se siguen usando, y las fotos de artista que faltan se vuelven a descargar.
- Se muestra la imagen de reserva habitual en vez de una imagen rota cuando una portada no carga.

## 1.0.2

- Arreglada la biblioteca que no mostraba canciones en Windows tras un escaneo correcto: las carpetas ahora coinciden con las rutas de Windows sin importar el separador, las mayúsculas de la letra de unidad ni la barra final.
- El descargador opcional arranca solo en Windows, sin ventana, guarda su registro en `%LOCALAPPDATA%\AudioForge Player\logs\downloader.log` y se cierra al cerrar el reproductor.
- Si el descargador no puede arrancar, se muestra dónde está su registro en vez de un mensaje genérico.
- El instalador del descargador para Windows funciona sin un acceso directo aparte.

## 1.0.1

- Arreglado el arranque en Windows: el Python incluido no encontraba los módulos del reproductor, así que el servidor se cerraba al abrir sin ningún mensaje.
- Se guarda un registro de arranque en `%LOCALAPPDATA%\AudioForge Player\logs\startup.log` y, si el reproductor no puede arrancar, se muestra un aviso con su ruta.
- Si falta Edge WebView2 o la ventana falla, la interfaz se abre en el navegador predeterminado con un icono en la bandeja del sistema.
- Nuevo `AudioForge Player (debug).cmd`, que abre el reproductor en una consola.
- `install.cmd` desbloquea los archivos descargados, detecta si se ejecuta desde dentro del zip, se comprueba a sí mismo e informa de cada paso.

## 1.0.0

- Actualizaciones firmadas desde las versiones de GitHub, con aviso, preparación automática y opción para desactivarlas. Sin una clave pública configurada, el reproductor solo avisa de las versiones nuevas.
- Las actualizaciones se aplican al reiniciar y, si la nueva versión no arranca, se vuelve a la anterior.
- El servidor se dividió en módulos más pequeños (ver `player/README.md`).
- Comprobación local de dependencias con reparación guiada, y el navegador como alternativa cuando la ventana nativa no puede abrirse.
- Extensiones locales cargadas desde la carpeta de datos.
- Identificación de los discos de música, para que la biblioteca siga funcionando cuando un disco se vuelve a conectar en otro punto de montaje.
- Vídeos musicales oficiales, fuentes de letras, traducción y romanización, resumen de escucha y los mixes de Descubrir.
- Se usan las carpetas de datos y caché del sistema, las cachés desechables tienen un límite y los registros rotan.
- Arreglados elementos ocultos que seguían viéndose, el idioma por defecto de la traducción de letras, los grupos de Descubrir con bibliotecas pequeñas y la etiqueta de álbum incompleto.
