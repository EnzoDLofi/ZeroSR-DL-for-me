R"glsl(
#version 450
layout(local_size_x=8, local_size_y=8) in;
layout(binding=0,rgba16f) writeonly uniform image2D radiance;
layout(binding=1,rg16f)   writeonly uniform image2D motion;
layout(binding=2,r32f)    writeonly uniform image2D zbuffer;
layout(binding=3,r32ui)   writeonly uniform uimage2D identity;
layout(binding=4,r8)      writeonly uniform image2D reactive;
layout(binding=0) uniform sampler2D material;
layout(binding=1) uniform sampler2D prior;
layout(location=0) uniform ivec2 size;
layout(location=1) uniform vec4 now;
layout(location=2) uniform vec4 before;
layout(location=3) uniform vec2 clock;
layout(location=4) uniform vec4 label; // picture displacement, current.xy and previous.zw
layout(location=5) uniform float bias;
layout(location=6) uniform int samples;
layout(location=7) uniform uint seed;
layout(location=8) uniform int flags; // actor, wind, glass, sparks, sensor grain, upstream filter
layout(location=9) uniform int reset;
layout(location=10) uniform uint frame;

)glsl"
#ifdef ZERO_STATION_ORACLE
R"glsl(
vec4 witnessPose;
vec2 witnessTimes;
#define now witnessPose
#define clock witnessTimes
)glsl"
#endif
R"glsl(const vec2 film=vec2(1920,1080), center=vec2(960,522);
const float focal=1230.;
const vec3 ink=vec3(.019,.031,.06), warm=vec3(.99,.67,.31), mint=vec3(.19,.83,.77);
const uint sky=0u, opaque=1u, leaves=2u, wire=3u, vehicle=4u, led=7u;

uint fold(uint x) {
    x ^= x>>16;
    x *= 0x7feb352du;
    x ^= x>>15;
    x *= 0x846ca68bu;
    return x ^ (x>>16);
}
float rand(ivec2 cell) {
    return float(fold(seed ^ (uint(cell.x)*11677u) ^ (uint(cell.y)*31859u))>>8) / 16777216.;
}
vec2 project(vec3 world, vec4 view) {
    vec3 d=world-view.xyz;
    float c=cos(view.w), s=sin(view.w);
    return center+focal*vec2(c*d.x-s*d.z,d.y)/(s*d.x+c*d.z);
}
vec3 plane(vec3 ray, float z) {
    return now.xyz + ray*((z-now.z)/ray.z);
}
float mapAt(vec2 xy, float z, float repeat, int channel) {
    // The material atlas uses real mipmaps. Never bias the display reference.
    float footprint=512.*repeat*z/focal*film.x/float(size.x);
    return textureLod(material,xy*repeat,log2(max(footprint,.02))+bias)[channel];
}
float travel(float t) { return -4.3 + .19*t; }
float bend(float y, float t) {
    return (flags&2)==0 ? 0. : .102*sin(.18*t+3.*y)+.035*sin(.34*t-7.*y);
}
vec2 tile(vec2 p, vec2 span) { return mod(p,span)-span*.5; }
bool box(vec2 p, vec2 halfSize) { return all(lessThan(abs(p),halfSize)); }

// A small, backlit platform sign. Three by five cells per glyph.
bool panelText(vec2 p) {
    ivec2 q=ivec2(floor(p));
    if (any(lessThan(q,ivec2(0))) || q.x>=24 || q.y>=5 || q.x%4==3) return false;
    const int glyphs[6]=int[6](0x6bad,0x7492,0x79a7,0x0,0x7b6f,0x73e7);
    return ((glyphs[q.x/4] >> (14-(q.x%4+3*q.y))) & 1)!=0;
}

struct Hit {
    vec3 rgb;
    vec3 world;
    vec3 last;
    uint kind;
    uint id;
    float mask;
};
Hit hit(vec3 rgb, vec3 p, uint kind, uint id) { return Hit(rgb,p,p,kind,id,0.); }

Hit trace(vec2 pixel) {
    vec2 base=(pixel-center)/focal;
    float c=cos(now.w), s=sin(now.w);
    vec3 ray=vec3(c*base.x+s,base.y,c-s*base.x);
    vec3 p=plane(ray,110.);
    vec3 horizon=mix(vec3(.12,.26,.52),vec3(.99,.66,.43),smoothstep(-.55,.09,ray.y));
    float sun=length(ray.xy/ray.z-vec2(.34,-.234));
    horizon+=vec3(.65,.44,.25)*exp(-10.*sun);
    float haze=mapAt(p.xy+vec2(28.,42.),110.,.021,0);
    horizon+=vec3(.04,.045,.055)*(haze-.5);
    if(sun<.034) horizon=vec3(1.,.94,.75);
    Hit a=hit(horizon,p,sky,1u);

    // A distant skyline and a tiled station facade. Geometry is in metres.
    p=plane(ray,46.);
    float tower=rand(ivec2(floor(p.x/4.8),15));
    if (p.y>-4.-11.*tower) {
        vec2 win=tile(p.xy,vec2(.76,1.1));
        bool lit=box(win,vec2(.255,.30)) &&
            rand(ivec2(floor(p.xy/vec2(.76,1.1))))>.56;
        a=hit(lit?vec3(.61,.46,.35):vec3(.065,.104,.175)+.087*tower,p,opaque,2u);
    } else if (p.y>-5.9-11.*tower && abs(mod(p.x,4.8)-.86)<.037) {
        a=hit(ink,p,wire,14u);
    }
    p=plane(ray,14.);
    if (p.y>1.7) {
        // Ray / horizontal-plane intersection gives perspective-correct ground motion.
        vec3 ground=now.xyz+ray*((1.7-now.y)/ray.y);
        vec2 slab=tile(ground.xz,vec2(.56,.65));
        float grit=mapAt(ground.xz,ground.z,.8,0);
        vec3 color=mix(vec3(.055,.078,.108),vec3(.28,.30,.31),grit);
        if(abs(slab.x)>.273||abs(slab.y)>.317) color*=.42;
        if(abs(ground.z-5.6)<.69) {
            float sleeper=abs(mod(ground.x,.38)-.19);
            color*=sleeper<.082 ? vec3(.36,.28,.21) : vec3(.16,.18,.22);
        }
        if(abs(ground.z-8.4)<.125) color=warm*.78;
        if(abs(ground.z-4.48)<.142) {
            vec2 dotCenter=tile(ground.xz,vec2(.056));
            color=warm*(length(dotCenter)<.016 ? .84 : .55);
        }
        if(abs(ground.z-5.2)<.046||abs(ground.z-6.)<.05) color=vec3(.37,.42,.44);
        a=hit(color,ground,opaque,3u);
    } else if(p.y>-3.35) {
        vec2 bay=tile(p.xy+vec2(.25,.42),vec2(3.15,3.8));
        float mortar=mapAt(p.xy,p.z,.46,1);
        vec3 color=vec3(.45,.235,.134)*(.38+.69*mortar);
        if (abs(bay.x)<1.29 && p.y> -2.68 && p.y<.82) {
            float pane=rand(ivec2(floor((p.xy+vec2(.25,.42))/vec2(3.15,3.8))));
            color=mix(vec3(.065,.13,.19),vec3(.88,.52,.20),pane*pane);
            if (p.y< -2.35||p.y> .59) color*=.45;
            if(abs(mod(p.x+.25,.525)-.26)<.018 || abs(mod(p.y+.12,.72)-.36)<.018) color=ink;
        }
        if (abs(bay.x)>1.43 || p.y< -3.18 || p.y>1.36)
            color=vec3(.22,.26,.28)*(.72+.4*mortar);
        a=hit(color,p,opaque,4u);
    }

    p=plane(ray,10.8);
    if (p.y> -2.13 && p.y< -1.93) {
        a=hit(p.y< -2.08?vec3(.36,.42,.49):ink,p,opaque,5u);
    }
    float pier=abs(mod(p.x+.6,4.)-2.);
    if(pier<.073 && p.y> -2.0 && p.y<1.7)
        a=hit(pier>.048 ? vec3(.06,.095,.13) : vec3(.18,.226,.24),p,opaque,6u);
    if(abs(mod(p.x+.6,4.)-2.)>1.26 && abs(p.y+1.896)<.035)
        a=hit(vec3(.99,.87,.59),p,opaque,7u);
    if(box(p.xy-vec2(2.15,-1.51),vec2(1.47,.33))) {
        a=hit(ink,p,opaque,8u);
        if(panelText((p.xy-vec2(.86,-1.74))/vec2(.103,.086))) a.rgb=warm;
        if(abs(p.y+1.255)<.013) {
            a.rgb=fract(p.x*.72-.025*clock.x)<.65 ? mint : ink;
            a.kind=led;
            a.mask=1.;
        }
    }

    // Two hanging cables and their narrow supports.
    p=plane(ray,8.1);
    float sag=.17*pow(abs(mod(p.x+2.8,5.6)-2.8),1.5);
    if(abs(p.y+1.72+sag)<.006 || abs(p.y+1.92+.12*p.x)<.004 ||
       (abs(mod(p.x,.82)-.41)<.007 && p.y> -2.43 && p.y< -1.72-sag))
        a=hit(vec3(.013,.02,.035),p,wire,9u);

    // The car is an independent occluder. Subtract its translation from
    // the previous point before applying the previous view projection.
    p=plane(ray,6.2);
    vec2 q=p.xy-vec2(travel(clock.x),.24);
    if ((flags&1)!=0 && box(q,vec2(2.85,1.24)) &&
        length(max(abs(q)-vec2(2.64,1.03),vec2(0)))<.21) {
        vec3 color=vec3(.75,.117,.056)*(.88+.15*mapAt(p.xy-vec2(travel(clock.x),0.),6.2,.28,0));
        if(q.y< -1.12 || q.y>1.02) color=ink;
        if(abs(q.y-.29)<.084) color=vec3(.92,.78,.49);
        if(abs(q.y+.45)<.44) {
            vec2 pane=tile(q,vec2(.795,2.));
            color=abs(pane.x)<.351 ? mix(vec3(.036,.081,.136),vec3(.27,.48,.52),
                clamp(-q.y+.11,0.,1.)) : ink;
            if(abs(pane.x)<.351) {
                float light=abs(mod(q.x+.58*q.y,1.64)-.82);
                if(q.y>-.29 && abs(mod(q.x,.449)-.225)<.176) color*=.48;
                if(light<.17) color=mix(color,vec3(.39,.64,.73),.29);
                if(abs(pane.x)>.227 && abs(q.y+.63)<.056)color=vec3(.77,.73,.48);
            }
            if(abs(pane.x)>.319)color*=.42;
            if(abs(pane.x)<.013)color=vec3(.79,.65,.38);
        }
        if(abs(q.x-1.92)<.022||abs(q.x-1.05)<.021)color=ink;
        if(abs(q.y-.942)<.008)color=ink;
        if(abs(q.y-.82)<.057 && abs(q.x)<.67 && fract(q.x*48.)<.45)color=ink;
        if(abs(q.y+1.06)<.012)color=vec3(.99,.64,.27);
        if(length(q-vec2(2.57,.59))<.095)color=vec3(1.,.81,.53);
        if(box(q-vec2(-1.25,.63),vec2(.76,.24))) {
            color=panelText((q-vec2(-1.95,.49))/.061)?ink:vec3(.92,.82,.55);
        }
        a=hit(color,p,vehicle,10u);
        a.last.x+=travel(clock.y)-travel(clock.x);
    }
    if ((flags&1)!=0 && abs(abs(q.x)-1.92)<.38 && q.y>1.16 &&
        length(vec2(abs(q.x)-1.92,q.y-1.14))<.33) {
        a=hit(ink,p,vehicle,11u);
        a.last.x+=travel(clock.y)-travel(clock.x);
    }

    // Wind bends each row of the plant horizontally. The inverse is exact
    // for a point on a leaf, so the foliage has its own motion label.
    p=plane(ray,3.72);
    vec2 branch=vec2(p.x-bend(p.y,clock.x),p.y);
    float stem=abs(branch.x)-2.34-.32*branch.y+.04*sin(3.8*branch.y);
    if (abs(stem)<.75 && abs(branch.y+.28)<1.36) {
        float u=abs(stem);
        float v=branch.y-.63*u+(stem>0. ? .13 : 0.);
        float r=rand(ivec2(floor(v/.218),stem<0. ? 5:7));
        float len=.24+.43*r;
        v=mod(v,.218)-.109;
        float beyond=mod(u-.025,.077)-.0385;
        float variation=rand(ivec2(floor(branch.y*4.5),floor(u/.077)));
        vec2 leaf=vec2((beyond+.49*v)/.028,(abs(v)-.05)/(.045+.024*variation));
        bool wood=u<.014 || (u<len && abs(v)<.004);
        if (wood || (u<len && dot(leaf,leaf)<1.)) {
            vec3 leafColor=mix(vec3(.018,.058,.041),vec3(.31,.46,.102),r*variation);
            a=hit(wood ? vec3(.077,.057,.044) : leafColor,p,leaves,branch.x<0.?12u:15u);
            a.last.x+=bend(p.y,clock.y)-bend(p.y,clock.x);
        }
    }

    p=plane(ray,2.7);
    float bar=abs(mod(p.x,.168)-.084);
    if(abs(p.y-.55)<.023 || abs(p.y-.96)<.013 ||
       (p.y>.55&&(bar<.004 || abs(mod(p.x+.58*p.y,.336)-.168)<.0029))) {
        a=hit(bar<.0015 || abs(p.y-.531)<.004 ? vec3(.51,.61,.68) : ink,p,wire,13u);
    }

    // A translucent layer has no single motion vector. Keep the geometry
    // beneath it and send the opacity, never a target-side motion label.
    p=plane(ray,2.05);
    if((flags&4)!=0) {
        float line=abs(mod(p.x+p.y*.58+.05*sin(.4*clock.x),.78)-.39);
        float opacity=.065+.19*exp(-16.*line)+.21*(1.-smoothstep(.005,.018,line));
        a.rgb=mix(a.rgb,vec3(.23,.54,.83),opacity);
        a.mask=max(a.mask,opacity);
    }
    if((flags&8)!=0) {
        vec2 cell=(p.xy+vec2(-.018,.042)*clock.x)*vec2(9.,8.);
        float r=rand(ivec2(floor(cell)));
        vec2 drop=fract(cell)-vec2(.1+.8*r,.11+.78*fract(r*37.));
        drop.x+=.24*drop.y;
        if(dot(drop,drop*vec2(4.,.22))<.0021 && r>.44) {
            a.rgb=mix(a.rgb,vec3(1.,.82,.22),.88);
            a.mask=max(a.mask,.88);
        }
    }
    a.rgb=clamp(a.rgb,vec3(0.),vec3(1.));
    return a;
}

)glsl"
#ifdef ZERO_STATION_ORACLE
#include "station_oracle.inc"
#else
R"glsl(void main() {
    ivec2 pixel=ivec2(gl_GlobalInvocationID.xy);
    if(any(greaterThanEqual(pixel,size))) return;
    vec2 pos=vec2(pixel)+.5-label.xy;
    vec2 stepSize=film/vec2(size);
    Hit mid=trace(pos*stepSize);
    vec3 rgb=mid.rgb;
    float mask=mid.mask;
    if(samples>1) {
        vec4 sum=vec4(0);
        for(int j=0;j<samples;++j) for(int i=0;i<samples;++i) {
            vec2 sub=(vec2(i,j)+.5)/float(samples)-.5;
            Hit a=trace((pos+sub)*stepSize);
            sum+=vec4(a.rgb,a.mask);
        }
        sum/=float(samples*samples);
        rgb=sum.rgb;
        mask=sum.a;
    }
    vec2 mv=reset!=0 ? vec2(0) : project(mid.last,before)/stepSize-pos;
    vec3 d=mid.world-now.xyz;
    float depth=.05/(sin(now.w)*d.x+cos(now.w)*d.z);
    vec2 prevPos=pos+mv+label.zw;
    if((flags&32)!=0 && reset==0 && all(greaterThanEqual(prevPos,vec2(.5))) &&
       all(lessThan(prevPos,vec2(size)-.5))) {
        float oldDepth=texelFetch(prior,ivec2(prevPos),0).a;
        if(abs(oldDepth-depth)<.035*depth) {
            vec3 old=textureLod(prior,prevPos/vec2(size),0).rgb;
            rgb=mix(rgb,clamp(old,rgb-.17,rgb+.17),.73*(1.-mask));
        }
    }
    if((flags&16)!=0) {
        float noise=rand(pixel+ivec2(139,241)*int(frame))-.5;
        rgb=clamp(rgb+noise*.064,vec3(0.),vec3(1.));
    }
    imageStore(radiance,pixel,vec4(rgb,depth));
    imageStore(motion,pixel,vec4(mv,0,0));
    imageStore(zbuffer,pixel,vec4(depth));
    imageStore(identity,pixel,uvec4((mid.id<<8)|mid.kind));
    imageStore(reactive,pixel,vec4(mask));
}
)glsl"
#endif
