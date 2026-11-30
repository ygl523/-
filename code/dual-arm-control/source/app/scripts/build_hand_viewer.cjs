// Optional build dependency: esbuild. Runtime uses the committed local bundle.
const path=require('path');
const esbuild=require(process.env.CCF_ESBUILD || 'esbuild');
const root=path.resolve(__dirname,'..');
esbuild.buildSync({entryPoints:[path.join(root,'web/hand-model-viewer-source.js')],bundle:true,format:'esm',outfile:path.join(root,'web/hand-model-viewer.js'),minify:true,legalComments:'eof',alias:{'three/examples/jsm':path.join(root,'web/vendor/three/examples/jsm'),'three':path.join(root,'web/vendor/three/build/three.module.js')}});
