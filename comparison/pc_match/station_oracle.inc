R"glsl(
#undef now
#undef clock
// Offline only. The regular renderer has no donor textures or access
// to this projection pass. Neither pass reads supersampled reference RGB.
layout(binding=5,rgba8) writeonly uniform image2DArray predicted;
layout(binding=6,rg32ui) writeonly uniform uimage2D support;
layout(binding=2) uniform sampler2DArray source;
layout(binding=3) uniform usampler2D pointCenter;
layout(binding=4) uniform usampler2DArray pointDonor;
layout(location=11) uniform ivec2 low;
layout(location=12) uniform int count;
layout(location=13) uniform vec4 poses[4];
layout(location=17) uniform vec4 donors[4]; // picture displacement, time, circular slot

Hit observation(int age,vec2 screen) {
    witnessPose=poses[age];
    witnessTimes=donors[age].zz;
    return trace(screen);
}
uint key(Hit a) { return (a.id<<8)|a.kind; }
bool same(Hit a,Hit b) { return key(a)==key(b); }

vec3 transport(Hit surface,vec3 point,int from,int to) {
    float t=donors[from].z,u=donors[to].z;
    if(surface.kind==vehicle) point.x+=travel(u)-travel(t);
    if(surface.kind==leaves) point.x+=bend(point.y,u)-bend(point.y,t);
    return point;
}
// Every station surface is a plane of constant z except the ground.
// Intersect the ray with the *hypothesized target surface*, even behind an
// occluder. The unchecked and checked arms consequently use one footprint.
vec3 intersectPlane(Hit surface,vec2 screen,vec4 eye) {
    vec2 q=(screen-center)/focal;
    float c=cos(eye.w),s=sin(eye.w);
    vec3 ray=vec3(c*q.x+s,q.y,c-s*q.x);
    float t=surface.id==3u ? (1.7-eye.y)/ray.y : (surface.world.z-eye.z)/ray.z;
    return eye.xyz+ray*t;
}
vec4 texel(int age,ivec2 xy) {
    vec4 v=texelFetch(source,ivec3(clamp(xy,ivec2(0),low-1),int(donors[age].w)),0);
    v.rgb=mix(v.rgb/12.92,pow((v.rgb+.055)/1.055,vec3(2.4)),greaterThan(v.rgb,vec3(.04045)));
    return v;
}
vec3 recenter(vec2 index) {
    ivec2 base=ivec2(floor(index));
    vec2 q=fract(index);
    vec3 a=mix(texel(0,base).rgb,texel(0,base+ivec2(1,0)).rgb,q.x);
    vec3 b=mix(texel(0,base+ivec2(0,1)).rgb,texel(0,base+ivec2(1,1)).rgb,q.x);
    return mix(a,b,q.y);
}
void emit(ivec2 p,int layer,vec4 total) {
    vec3 c=total.rgb/max(1.,total.a);
    c=mix(12.92*c,1.055*pow(c,vec3(1./2.4))-.055,greaterThan(c,vec3(.0031308)));
    imageStore(predicted,ivec3(p,layer),vec4(c,total.a>0. ? 1. : 0.));
}

void main() {
    ivec2 p=ivec2(gl_GlobalInvocationID.xy);
    if(any(greaterThanEqual(p,size))) return;
    // Match renderer arithmetic exactly. Multiplying by film first and then
    // dividing can move center rays across thin geometry at native scale.
    vec2 stepSize=film/vec2(size), inputStep=film/vec2(low);
    vec2 screen=(vec2(p)+.5)*stepSize;
    Hit target=observation(0,screen);
    vec4 current=vec4(0),priorOnly=vec4(0),unchecked=vec4(0),priorUnchecked=vec4(0);
    uint masks=0u;
    emit(p,0,vec4(recenter(screen*vec2(low)/film+donors[0].xy-.5),1.));
    for(int age=0;age<count;age++) {
        uint bit=1u<<age;
        vec3 world=transport(target,target.world,0,age);
        vec2 q=age==0 ? screen : project(world,poses[age]);
        if(any(lessThan(q,vec2(0))) || any(greaterThanEqual(q,film))) continue;
        masks|=bit;
        // Test direct visibility at this time. Earlier donors may survive
        // a one-frame occlusion. No nearest-neighbor flow chain is used.
        bool seen=age==0 || same(target,observation(age,q));
        if(seen) masks|=bit<<4;
        vec2 labelXY=donors[age].xy;
        ivec2 nearest=ivec2(floor(q*vec2(low)/film+labelXY));
        for(int iy=-1;iy<=1;++iy) for(int ix=-1;ix<=1;++ix) {
            ivec2 pixel=nearest+ivec2(ix,iy);
            if(any(lessThan(pixel,ivec2(0)))||any(greaterThanEqual(pixel,low))) continue;
            vec2 sourcePos=(vec2(pixel)+.5-labelXY)*inputStep;
            vec3 surfacePoint=intersectPlane(target,sourcePos,poses[age]);
            vec3 dest=transport(target,surfacePoint,age,0);
            vec2 destPos=age==0 ? sourcePos : project(dest,poses[0]);
            vec2 offset=(destPos-screen)*vec2(size)/film;
            if(any(lessThan(offset,vec2(-.5))) || any(greaterThanEqual(offset,vec2(.5)))) continue;
            masks|=bit<<24;
            // Ignore a source HUD even in the unchecked baseline.
            vec4 tap=texel(age,pixel);
            if(tap.a<.5) continue;
            masks|=bit<<8;
            unchecked+=tap;
            if(age>0) priorUnchecked+=tap;
            // Independently test the actual shifted donor and its forward
            // projection. A visible center does not guarantee a visible tap.
            uint donor=texelFetch(pointDonor,ivec3(pixel,int(donors[age].w)),0).r;
            if(key(target)!=donor) continue;
            masks|=bit<<12;
            if(age>0 && !same(target,observation(0,destPos))) continue;
            masks|=bit<<16;
            if(!seen) continue;
            masks|=bit<<20;
            if(age==0) current+=tap;
            else priorOnly+=tap;
        }
    }
    emit(p,1,current);
    emit(p,2,priorOnly);
    emit(p,3,current+priorOnly);
    emit(p,4,unchecked);
    emit(p,5,priorUnchecked);
    uint witness=key(target);
    uint ordinary=texelFetch(pointCenter,p,0).r;
    if(witness!=ordinary) {
        // A 1/1000 pixel shift along either axis must explain each
        // discrepancy with the unmodified renderer. Always exclude it.
        for(int i=-1;i<=1;i++) for(int j=-1;j<=1;j++) {
            if(i==0 && j==0) continue;
            Hit edge=observation(0,screen+.001*stepSize*vec2(i,j));
            if(key(edge)==ordinary) witness|=1u<<25;
        }
    }
    if(target.mask>0.) witness|=1u<<24;
    imageStore(support,p,uvec4(masks,witness,ordinary,0));
}
)glsl"
