function lyricsCover(url, thumbnailSize, largeSize = 4) {
  let next = null;
  const shown = new WeakMap();

  function load(src) {
    const image = new Image();
    const cover = { image, ready: false };
    image.src = src;
    cover.decoded = image.decode().then(() => {
      cover.ready = true;
      return image;
    }, () => null);
    return cover;
  }

  function covers(key) {
    return { key, small: load(url(key, thumbnailSize)), large: load(url(key, largeSize)) };
  }

  return {
    preload(key) {
      if (next?.key !== key) next = key ? covers(key) : null;
    },
    show(image, key) {
      const previous = shown.get(image);
      if (previous?.key === key) return;
      const current = { key };
      shown.set(image, current);

      function display(cover) {
        if (!cover || shown.get(image) !== current || !image.isConnected) return;
        cover.alt = image.alt;
        if (image.id) cover.id = image.id;
        shown.set(cover, current);
        shown.delete(image);
        image.replaceWith(cover);
        image = cover;
      }

      if (!key) {
        display(new Image());
        return;
      }
      const { small, large } = next?.key === key ? next : covers(key);
      display(large.ready ? large.image : small.image);
      if (!large.ready) large.decoded.then(display);
    }
  };
}
