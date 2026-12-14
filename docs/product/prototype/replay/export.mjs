import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
const require = createRequire(new URL('../../../../apps/web/package.json',import.meta.url));
const {renderToStaticMarkup} = require('react-dom/server');
const {createElement} = require('react');
const icons = require('lucide-react');
const read = file => readFileSync(new URL(file,import.meta.url),'utf8');
const vendor = file => read('../../../../apps/web/node_modules/'+file);
const output = process.argv[2];
if (!output) throw new Error('请指定一个新的 HTML 文件名');
const names = ('Waypoints ChartCandlestick GitCompareArrows History NotebookPen Sun Moon Search X ArrowDown '+
 'SkipBack SkipForward Play Pause ArrowUp ArrowUpRight ArrowDownRight ChevronsRight ChevronsLeft PanelRight '+
 'ArrowRight ArrowLeft ChevronDown ChevronRight ChevronLeft ArrowDownUp Plus Maximize2 Minimize2 '+
 'LineChart Check PenLine Bookmark ListFilter Info RotateCcw Clock3 ScanLine CalendarDays TriangleAlert '+
 'GripVertical Pin Star Dot ArrowRightLeft Download ChevronUp Lightbulb Timer BookOpen Minus MousePointer2 '+
 'List Filter Rows3 Focus CalendarClock Zap CircleHelp MoveHorizontal Waves Activity PencilLine Copy').split(' ');
const symbols = names.map(name=>{
 if(!icons[name]) throw new Error(name);
 const svg = renderToStaticMarkup(createElement(icons[name]));
 return '<symbol id="i-'+name+'" viewBox="0 0 24 24">'+svg.replace(/^<svg[^>]*>|<\/svg>$/g,'')+'</symbol>';
}).join('');
const sample = JSON.parse(read('../desk.js').split('\n').find(l=>l.startsWith('const sample=')).slice(13).replace(/;$/,''));
const rows=Object.values(sample).map(x=>x.rows);
if (rows.some(series=>series.length!==rows[0].length || series.some((r,i)=>r[0]!==rows[0][i][0]))) throw Error('交易日未对齐');
const script=code=>'<script>\n'+code.replaceAll('</script>', '<\\/script>')+'\n</script>';
const license=['lightweight-charts/LICENSE','lucide-react/LICENSE','d3/LICENSE'].map(vendor).concat(read('type/OFL.txt')).join('\n');
const code = [vendor('d3/dist/d3.min.js'),vendor('lightweight-charts/dist/lightweight-charts.standalone.production.js'),
 ...['candles.js','duo.js'].map(read), '(()=>{\nconst records='+JSON.stringify(sample)+';\n'+
 ['model.js','tracks.js','details.js','practice.js','desk.js'].map(read).join('\n')+'\n})();'].map(script).join('\n');
const font = readFileSync(new URL('type/mono.woff2',import.meta.url)).toString('base64');
const html=read('frame.html').replace('/*CSS*/',()=>read('stage.css').replace('FONTDATA',font))
 .replace('<!--ICONS-->',()=>symbols)
 .replace('<!--SCRIPTS-->',()=>code+'<script type="text/plain" id="licenses">'+license+'</script>');
writeFileSync(output,html,{flag:'wx'});
