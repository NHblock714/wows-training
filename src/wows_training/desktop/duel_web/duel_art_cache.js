'use strict';

// Retain decoded local artwork across the archive, harbor carousel and battle reveals.
const DuelArtCache = (() => {
  const entries=new Map(), maxEntries=36, maxPixels=10*1024*1024;
  let busy=0, pixels=0;
  function trim(){
    for(const [url,item] of entries){
      if(entries.size<=maxEntries && pixels<=maxPixels)break;
      if(item.state==='loading')continue;
      entries.delete(url);
      pixels-=item.pixels;
      if(item.state==='queued')item.finish(false);
    }
  }
  function pump(){
    for(const item of entries.values()){
      if(busy>=3)break;
      if(item.state!=='queued')continue;
      busy++;
      item.state='loading';
      const img=new Image();
      img.decoding='async';img.src=item.url;
      img.decode().then(()=>{
        item.state='ready';item.image=img;
        item.pixels=img.naturalWidth*img.naturalHeight;
        pixels+=item.pixels;
        item.finish(true);
      },()=>{
        entries.delete(item.url);
        item.finish(false);
      }).finally(()=>{busy--;trim();pump();});
    }
  }
  function load(url){
    if(typeof url!=='string'||!/^(?:(?:hulls|cards|ability_art|folio_art)\/)?[\w-]+\.(?:webp|png)$/i.test(url)){
      return Promise.resolve(false);
    }
    const known=entries.get(url);
    if(known){
      entries.delete(url);entries.set(url,known);
      return known.promise;
    }
    let finish;
    const promise=new Promise(resolve=>{finish=resolve;});
    entries.set(url,{url,promise,finish,state:'queued',pixels:0,image:null});
    trim();pump();
    return promise;
  }
  return {load,peek:url=>entries.get(url)?.state==='ready'};
})();
