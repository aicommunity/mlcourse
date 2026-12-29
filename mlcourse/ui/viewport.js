// A viewport belongs to one open lesson. Never put it in a graded or saved state.
export function plotView(initial,steps){
 return {initial,steps,frames:new Map(),overview:false,exits:[]}
}

function extent(points){
 let left=Infinity,right=-Infinity,low=Infinity,high=-Infinity
 for(const [x,y] of points){
   if(!Number.isFinite(x)||!Number.isFinite(y))continue
   left=Math.min(left,x);right=Math.max(right,x)
   low=Math.min(low,y);high=Math.max(high,y)
 }
 return left===Infinity?null:[left,right,low,high]
}

function exceeds(value,side,base){
 const axis=side<2?0:2
 const distance=(value-base[side])*(side%2?1:-1)
 return distance>1e-8*(base[axis+1]-base[axis])
}

function geometry(s,includeGuides=true,base=null){
 const ranges=[],outside=new Set()
 const add=(name,pts)=>{
   if(!pts?.length)return
   const box=extent(pts)
   if(!box)return
   ranges.push([box[0],box[2]],[box[1],box[3]])
   if(base&&box.some((v,i)=>exceeds(v,i,base)))outside.add(name)
 }
 add('точки',s.points)
 add('центры',s.centers)
 add('отметки',s.markers)
 if(s.focus)add('выбранная точка',[s.focus])
 for(const l of s.lines||[]){
   // Two-point separators on classification fields extend arbitrarily far.
   // The same fields can also contain finite contours (Parzen, LDA, QDA).
   const guide=l.xy.length===2&&(s.lineHandles?.kind==='normal_bias'||(s.heat&&!s.continuous))
   if(includeGuides||!guide)add(l.label?'«'+l.label+'»':'линия',l.xy)
 }
 if(s.radiusParam&&s.radiusCenter){
   const [x,y]=s.radiusCenter,r=s.radiusValue
   add('окружность',[[x-r,y-r],[x+r,y+r]])
 }
 return {bounds:extent(ranges),outside:[...outside]}
}

function initialBounds(s){
 if(s.bounds)return s.bounds.slice()
 if(s.heat?.bounds)return s.heat.bounds.slice()
 const {bounds:box}=geometry(s)
 if(!box)return null
 const [x0,x1,y0,y1]=box
 const dx=(x1-x0)*.09||1,dy=(y1-y0)*.09||1
 return [x0-dx,x1+dx,y0-dy,y1+dy]
}

function signature(slot,s,state){
 // Different data sets can have the same axis labels but vastly different ranges.
 const {source,data,task,shape}=state?.params||{}
 return JSON.stringify([slot,s.axes,!!s.diagram,!!s.heat,s.lineHandles?.kind,
                        source,data,task,shape])
}

function workingBounds(view,slot,s,key){
 const id=signature(slot,s,view.state)
 if(!view.frames.has(id)){
   const original=slot==='main'?view.initial:slot==='comparison'?view.initial?.comparison:null
   const ref=original&&signature(slot,original,view.initial.state)===id?original:s
   let base=initialBounds(ref)
   if(!base)return null
   // Leave room for both axes even at p=2, when the unit contour is a circle.
   if(slot==='main'&&(key==='02.01'||key==='X.01'))base=[-3,3,-2.1,2.1]
   if(slot==='comparison'&&key==='03.08'&&view.steps>0)base=[0,view.steps,0,Math.max(1.05,base[3])]
   view.frames.set(id,base)
 }
 return view.frames.get(id)
}

// Expand only the side that was exceeded. A small margin keeps handles grabbable.
// Keep the original data rectangle in view even if the whole line has escaped.
export function frameFor(s,view,slot,key,isometric){
 if(!view||s.diagram)return {bounds:initialBounds(s),exits:[]}
 if(view.frozen?.has(slot))return {bounds:view.frozen.get(slot),exits:[]}
 const base=workingBounds(view,slot,s,key)
 const {bounds:data,outside}=geometry(s,false,base)
 if(!data||!base)return {bounds:base,exits:[]}
 const bounds=base.slice(),exits=[]
 for(let i=0;i<4;i++){
   const dir=i%2?1:-1
   const axis=i<2?0:2
   const span=base[axis+1]-base[axis]
   const extra=(data[i]-base[i])*dir
   if(!exceeds(data[i],i,base))continue
   exits.push(i)
   if(view.overview)bounds[i]=data[i]+dir*.06*(span+extra)
 }
 if(exits.length)view.exits.push({slot,exits,outside})
 if(view.overview&&isometric&&exits.length){
   // Avoid a paper-thin plot for highly elongated contours.
   const w=bounds[1]-bounds[0],h=bounds[3]-bounds[2]
   const dx=Math.max(0,h*.95-w)/2,dy=Math.max(0,w*.45-h)/2
   bounds[0]-=dx;bounds[1]+=dx;bounds[2]-=dy;bounds[3]+=dy
 }
 return {bounds,exits:view.overview?[]:exits}
}

// A static report has no overview button. For compatible snapshots, use the
// union of both full frames so the dashed and solid lines can be compared.
export function snapshotView(s,other=null,isometric=false){
 const view={...plotView(s),state:s.state,overview:true}
 if(other){
   const a=frameFor(s,view,'main','',isometric).bounds
   const b=frameFor(other,snapshotView(other),'main','',isometric).bounds
   if(a&&b)view.frozen=new Map([['main',a.map((v,i)=>i%2?Math.max(v,b[i]):Math.min(v,b[i]))]])
 }
 return view
}

// Clip handles parametrically, keeping them on the actual model line.
// If the segment is entirely outside, the overview still exposes both endpoints.
export function visibleHandles(handles,[x0,x1,y0,y1]){
 if(handles?.kind!=='slope_intercept')return handles
 const {p1,p2}=handles
 let start=0,end=1
 for(const [axis,low,high] of [[0,x0,x1],[1,y0,y1]]){
   const delta=p2[axis]-p1[axis]
   if(!delta){
     if(p1[axis]<low||p1[axis]>high)return null
     continue
   }
   const a=(low-p1[axis])/delta,b=(high-p1[axis])/delta
   start=Math.max(start,Math.min(a,b));end=Math.min(end,Math.max(a,b))
 }
 if(end<=start)return null
 const at=t=>p1.map((v,i)=>v+(p2[i]-v)*t)
 return {...handles,p1:at(start),p2:at(end)}
}
