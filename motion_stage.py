"""Local 620px stage. One opaque drawing at a time, driven by elapsed audio time."""
import math
import wave
from bisect import bisect_right

import cv2
import numpy as np

IMPACT = 4.50
INK = (24, 18, 15, 255)
GOLD = (192, 133, 54, 255)
BROWN = (100, 60, 32, 255)
CREAM = (244, 222, 185, 255)
OLIVE = (77, 75, 55, 255)
SKIN = (240, 193, 161, 255)
WHITE = (252, 248, 238, 255)
sin, cos, pi = math.sin, math.cos, math.pi


def ease(t, a, b):
    u = min(1., max(0., (t-a)/(b-a)))
    return u*u*(3-2*u)


def tangent(a, b, c, h, k):
    left, right = (b-a)/h, (c-b)/k
    if left*right <= 0:
        return 0.
    return 3*(h+k)/((2*k+h)/left+(2*h+k)/right)


class Track:
    """Time-weighted Hermite tangents, no overshoot at wrist reversals."""
    def __init__(self, *keys):
        self.times = [k[0] for k in keys]
        self.values = [k[1:] for k in keys]
        rest = (0.,)*len(self.values[0])
        self.rates = [rest]
        for i in range(1, len(keys)-1):
            a,b,c = keys[i-1:i+2]
            self.rates.append(tuple(tangent(x,y,z,b[0]-a[0],c[0]-b[0])
                                    for x,y,z in zip(a[1:],b[1:],c[1:])))
        self.rates.append(rest)

    def __call__(self, t):
        i = bisect_right(self.times, t)-1
        if i < 0:
            return self.values[0]
        if i+1 == len(self.times):
            return self.values[i]
        h = self.times[i+1]-self.times[i]
        u = (t-self.times[i])/h
        v = u*u*(3-2*u)
        return tuple(a+(b-a)*v+h*u*(1-u)*((1-u)*p-u*q)
                     for a,b,p,q in zip(self.values[i],self.values[i+1],self.rates[i],self.rates[i+1]))


def point(x,y):
    return round(x),round(y)


class Pose:
    def __init__(self,x,y,sx,sy,angle,ax=240,ay=240):
        r = math.radians(angle)
        self.a, self.b = cos(r)*sx, -sin(r)*sy
        self.d, self.e = sin(r)*sx, cos(r)*sy
        self.x,self.y = x-self.a*ax-self.b*ay, y-self.d*ax-self.e*ay

    def __call__(self,x,y):
        return self.a*x+self.b*y+self.x,self.d*x+self.e*y+self.y

    def paint(self,dst,image):
        h,w = image.shape[:2]
        corners = [self(0,0),self(w,0),self(w,h),self(0,h)]
        xs,ys = zip(*corners)
        x,y = max(0,int(min(xs))-1),max(0,int(min(ys))-1)
        r,b = min(dst.shape[1],int(max(xs))+2),min(dst.shape[0],int(max(ys))+2)
        if r <= x or b <= y:
            return
        m = np.array(((self.a,self.b,self.x-x),(self.d,self.e,self.y-y)))
        tile = cv2.warpAffine(image,m,(r-x,b-y),flags=cv2.INTER_LINEAR)
        stamp(dst[y:b,x:r], tile)


def stamp(dst,tile):
    # Binary coverage for the hand-inked silhouettes. Never mix two poses.
    coverage = cv2.compare(cv2.extractChannel(tile,3),125,cv2.CMP_GT)
    cv2.insertChannel(coverage,tile,3)
    cv2.copyTo(tile,coverage,dst)


def draw_icons(dst,icons,x,y,size,angle):
    if size<2:
        return
    for i in reversed(range(len(icons))):
        im = icons[i]
        s = size/max(im.shape[:2])
        Pose(x+i*size*.20,y-i*size*.08,s,s,angle+i*13,
             im.shape[1]/2,im.shape[0]/2).paint(dst,im)


def limb(dst,p,q,r1,r2,cuff=False):
    x,y = p
    dx,dy = q[0]-x,q[1]-y
    length=max(1,math.hypot(dx,dy))
    nx,ny=-dy/length,dx/length
    def at(t,s,edge=0):
        rad=r1+(r2-r1)*t+edge
        return point(x+dx*t+nx*rad*s,y+dy*t+ny*rad*s)
    def band(u,v,color,edge=0):
        pts = [at(u,-1,edge),at(u,1,edge),at(v,1,edge),at(v,-1,edge)]
        cv2.fillConvexPoly(dst,np.int32(pts),color)
    for color,extra in [(INK,2),(GOLD,0)]:
        band(0,1,color,extra)
        cv2.circle(dst,point(*p),round(r1)+extra,color,-1)
        cv2.circle(dst,point(*q),round(r2)+extra,color,-1)
    for u in ([.14,.44] if cuff else [.23,.66]):
        band(u,u+.092,BROWN)
        band(u+.092,u+.145,CREAM)
        band(u+.145,u+.177,BROWN)
    if cuff:
        band(.61,1,INK,2)
        cv2.circle(dst,point(*q),round(r2),OLIVE,-1)
        band(.64,1,OLIVE)
        for u in (.675,.79):
            band(u,u+.048,WHITE)
    else:
        cv2.line(dst,at(.86,-1),at(.93,-.4),BROWN,2)


# World-space hand targets stay continuous across the cut from front to back.
# The file and the fingers share this track until the exact frame of impact.
grip = Track(
    (0,203,371,-12),(.26,219,366,-5),(.56,185,367,-15),
    (.93,161,396,-24),(1.18,167,372,-10),(1.32,216,379,3),
    (1.50,283,349,14),(1.65,337,316,21),(1.83,374,293,31),
    (2.01,433,354,22),(2.21,444,406,7),(2.46,420,431,-9),
    (2.88,392,385,2),(3.20,367,368,-11),(3.49,355,329,-8),
    (3.81,373,248,8),(4.06,424,172,24),(4.21,433,162,25),
    (4.37,365,153,-19),(4.44,375,145,-14),(IMPACT,431,188,24),
    (4.66,461,278,55),(4.86,427,331,50),(5.14,395,343,33),
    (5.48,380,372,22),(5.96,364,387,0),(6.45,357,391,0),(7.04,367,389,0))
# x, y, overall scale and lean of the spine, anchored at the waistband.
back = Track((2.05,346,409,1.08,-6),(2.36,359,411,1.04,-4),
             (2.90,324,387,.946,-3),(3.65,287,368,.84,2),
             (4.17,288,360,.82,6),(4.39,274,364,.835,-5),
             (4.57,298,369,.85,10),(4.86,305,375,.84,7),
             (5.27,292,372,.835,-3),(5.94,281,374,.84,0),
             (6.80,285,375,.85,-2),(7.13,303,376,.88,7))
# The elbow leads a sleeve wipe and lags the slap.
elbow = Track((.39,173,469),(.9,185,474),(1.17,123,423),
              (1.41,140,320),(1.61,174,291),(1.83,246,265),
              (1.93,346,258),(2.12,422,320),(2.6,417,330),(3.24,377,302),
              (3.55,372,281),(3.93,390,237),(4.18,402,209),
              (4.39,418,195),(4.52,405,241),(4.76,396,285),
              (5.35,371,305),(6.25,353,312),(7.1,366,315))


def arm(dst,t,shoulder,scale,icons,shift,front=False):
    gx,gy,ang=grip(t)
    ex,ey=elbow(t)
    dx,dy=shift
    gx,gy,ex,ey=gx+dx,gy+dy,ex+dx,ey+dy
    yaw=math.atan2(gy-ey,gx-ex)
    length=math.hypot(gx-ex,gy-ey)
    c,s=cos(yaw),sin(yaw)
    reach=min(20*scale,length*.33)
    wrist=(gx-reach*c,gy-reach*s)
    r=(27 if front else 22)*scale
    limb(dst,shoulder,(ex,ey),r*1.12,r)
    limb(dst,(ex,ey),wrist,r,r*.73,True)
    skin=round(12*scale)
    cv2.circle(dst,point(gx-4*c,gy-4*s),skin+2,INK,-1)
    cv2.circle(dst,point(gx-4*c,gy-4*s),skin,SKIN,-1)
    if t<IMPACT:
        draw_icons(dst,icons,gx,gy-18,51,ang)
    for i in (-1,0,1):
        px,py=point(gx+i*6*scale,gy+4*scale+abs(i))
        cv2.ellipse(dst,(px,py),(max(3,round(4*scale)),round(7*scale)),ang*.5,0,360,INK,-1)
        cv2.ellipse(dst,(px,py),(max(2,round(3*scale)),round(5*scale)),ang*.5,0,360,SKIN,-1)


def launch(dst,t,icons,shake):
    u=(t-IMPACT)/.76
    if not (icons and 0<=u<=1):
        return
    gx,gy,a=grip(IMPACT)
    # Slap to the right, then a receding arc into the opening.
    x=gx+83*u-139*u*u+shake[0]
    y=gy-18-218*u+264*u*u+shake[1]
    draw_icons(dst,icons,x,y,51*(1-u**1.6),a+685*u)


def speech_track(path):
    # Read only the opening shout. Attack/release smoothing suppresses chatter.
    samples=[]
    try:
        with wave.open(str(path),'rb') as wav:
            if wav.getsampwidth()!=2:
                return None
            n=wav.getframerate()//50
            for i in range(95):
                raw=np.frombuffer(wav.readframes(n),dtype='<i2')
                if not raw.size:
                    break
                level=min(1.,float(np.abs(raw.astype(np.float32)).mean())/3700.)
                prev=samples[-1][1] if samples else 0.
                samples.append((i/50.,prev+(.60 if level>prev else .30)*(level-prev)))
    except (OSError, EOFError, wave.Error):
        return None
    return Track(*samples) if len(samples)>2 else None


class Motion:
    def __init__(self,frames,audio=None):
        self.speech=speech_track(audio) if audio else None
        self.frames=frames
        # Cut only the animated arm from an in-memory copy of the source cel.
        self.front=frames['k03'].copy()
        cv2.fillPoly(self.front,[np.int32([(0,235),(159,235),(178,271),(178,355),
                      (169,388),(148,461),(0,479)])],(0,0,0,0))
        self.turn=frames['bd04'].copy()
        cv2.fillPoly(self.turn,[np.int32([(280,141),(480,141),(480,385),(311,383),
                     (300,285),(269,206)])],(0,0,0,0))
        self.rear=frames['k07'].copy()
        cv2.fillPoly(self.rear,[np.int32([(310,88),(480,88),(480,240),(316,240),
                                         (313,176),(313,129)])],(0,0,0,0))
        self.legs=(self.rear[304:,160:246].copy(),self.rear[304:,246:330].copy())
        self.rear[309:]=0
        # Dip the crown behind the hood independently of shoulder movement.
        self.bowed=[]
        for n in range(16):
            folded=self.rear.copy()
            folded[:85]=0
            folded[n:85]=cv2.resize(self.rear[:85],(480,85-n))
            self.bowed.append(folded)
        # The camera moves into a half-length close-up on the way back.
        self.return_legs=frames["k12"][315:,75:270].copy()
        self.return_top=frames["k12"][:325].copy()

    def actor(self,dst,t,icons,shift):
        dx,dy=shift
        if t<.40:
            u=ease(t,0,.4)
            scale=.87+.056*sin(pi*u)
            key='k01' if t<.115 else 'k02'
            x,y=(235,195) if key=='k01' else (236,196)
            pose=Pose(294+3*u,334-10*sin(pi*u),scale,scale,1.2*sin(17*t),x,y)
            pose.paint(dst,self.frames[key])
            finger=pose(*((148,255) if key=='k01' else (161,250)))
            g=grip(t)
            align=ease(t,.19,.40)
            draw_icons(dst,icons,(1-align)*(finger[0]-13)+align*g[0],
                       (1-align)*(finger[1]-17)+align*(g[1]-18),51,g[2])
        elif t<1.87:
            up=ease(t,1.32,1.87)
            push=ease(t,.4,.61)-ease(t,1.04,1.32)
            scale=1.055+.048*push-.08*up
            pose=Pose(295+38*up,325-18*push-108*up+3*sin(t*21),
                      scale*(1-.12*up),scale*(1+.012*sin(t*21)),1.6*sin(t*10)+7*up,248,182)
            # Vary the actual mouth opening instead of alternating full torsos.
            cel=self.front.copy()
            aperture=self.speech(t)[0] if self.speech else .5+.5*sin(t*19.4)
            mouth=self.front[202:232,219:260]
            h=round(10+20*aperture)
            cel[202:232,219:260]=cv2.copyMakeBorder(cv2.resize(mouth,(41,h)),(30-h)//2,(31-h)//2,0,0,cv2.BORDER_REPLICATE)
            if pose(245,449)[1] < 620:
                px,py=pose(245,449)
                Pose(px+3,py,1.02,1.05,5,97,0).paint(dst,self.return_legs)
            pose.paint(dst,cel)
            arm(dst,t,pose(189,282),scale,icons,shift,True)
        elif t<2.15:
            u=ease(t,1.87,2.15)
            # The same moving wrist spans the three-quarter and rear views.
            pose=Pose(332+14*u,461-52*u,.95+.07*u,1.04,5-10*u,246,306)
            pose.paint(dst,self.turn)
            arm(dst,t,pose(274,170),1.01,icons,shift)
        elif t<7.05:
            x,y,scale,angle=back(t)
            step=(t-2.15)*pi*3.15
            walk=ease(t,2.15,2.36)*(1-ease(t,3.46,3.86))
            cry=ease(t,5.43,5.94)*(1-ease(t,6.80,7.04))
            breath=cry*(.5-.5*cos((t-5.48)*14))**2
            x+=dx+5*sin(step)*walk
            y+=dy-7*walk*sin(step)**2
            angle+=walk*2.5*sin(step)-2.6*cry+1.4*breath
            legs=Pose(x,y,scale,scale,angle*.22,246,304)
            for side,leg in zip((-1,1),self.legs):
                lift=max(0,side*sin(step))**2*walk
                spread=2+8*ease(t,3.64,4.31)-6*ease(t,5,5.89)
                lx,ly=legs(246+side*28,304)
                swing=side*(-spread+walk*8*cos(step))
                Pose(lx,ly,scale,scale*(1-.16*lift),swing,
                     58 if side<0 else 28,0).paint(dst,leg)
            pose=Pose(x,y,scale*(1+.009*breath),scale*(1-.045*breath),angle,246,304)
            # Bridge the two hip pivots under the hem when the stance opens.
            cv2.ellipse(dst,point(x,y+7*scale),(round(47*scale),round(17*scale)),
                        angle,0,360,(31,30,28,255),-1)
            pose.paint(dst,self.bowed[round(cry*9+6*breath)])
            arm(dst,t,pose(301,148),scale,icons,shift)
        else:
            u=ease(t,7.05,8.84)
            phase=(t-7.05)*pi*3.0
            stroll=sin(pi*u)**.5
            if t<7.21:
                swing=ease(t,7.05,7.21)
                Pose(303+8*swing,376+4*swing,.85,.88,6-3*swing,246,306).paint(dst,self.frames['bd04'])
            elif t<8.74:
                key='k11' if t<7.76 else 'k12'
                ax,ay=(193,305) if key=='k11' else (166,320)
                scale=.87+.29*u
                center=300-26*u+7*sin(phase)*stroll
                waist=377+94*u-9*sin(phase)**2*stroll
                if key=='k11':
                    Pose(center,waist,scale,scale,3*sin(phase)*stroll,ax,ay).paint(dst,self.frames[key])
                else:
                    step=sin(phase)*stroll
                    Pose(center,waist,scale,scale,step*7,91,5).paint(dst,self.return_legs)
                    Pose(center,waist,scale,scale,step*2.7,ax,ay).paint(dst,self.return_top)
            else:
                v=ease(t,8.74,9.02)
                pose=Pose(297,218+121*v,.93,.94,-3*(1-v),247,191)
                if v<.94:
                    hx,hy=pose(249,450)
                    Pose(hx,hy,1.12,1,0,96,0).paint(dst,self.return_legs)
                pose.paint(dst,self.frames['k04'])


class Cloth:
    """Re-map each panel separately so gathering the silver side uncovers real space."""
    def __init__(self,curtain):
        self.src=curtain
        self.x=np.arange(500,dtype=np.float32)[None,:]
        self.y=np.arange(385,dtype=np.float32)[:,None]
        self.depth=np.maximum(0,(self.y-23)/362)
        self.grid_y=np.broadcast_to(self.y,(385,500)).copy()
        self.rod=curtain[:24].copy()

    def paint(self,dst,t,sky,shift):
        if not 1.07<t<9.18:
            return
        moving=1-ease(t,1.07,1.80)+ease(t,8.43,9.18)
        age=max(0.,t-IMPACT)
        flutter=sin(age*20)*math.exp(-age*2.9)
        amount=(1-math.exp(-age*16))*(1-ease(t,7.02,8.57))
        x=round(55+moving*116+shift[0]*.68)
        y=round(47-moving*437+shift[1]*.68)
        sway=(np.sin(self.depth*3+t*3.5)*3+moving*33)*self.depth
        left=251+sway
        right=249+amount*(151+8*np.sin(self.depth*5))+sway+flutter*32*self.depth
        # The original sheet has a large empty gap. Keep the rod intact.
        mx=np.where(self.x<left, 29+(self.x-29)*155/(left-29),
                    315+(self.x-right)*153/(471-right))
        mx[(self.x>=left)&(self.x<right)]=-2
        panel=cv2.remap(self.src,mx,self.grid_y,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
        panel[:24]=self.rod
        # Keep the rail unscaled and connect the pleats across the old gap.
        for at in (192,219,245):
            cv2.ellipse(panel,(at,21),(4,12),0,0,360,INK,2)
        if age>0 and amount>0:
            Pose(x+245,y+26,1,1,0,0,0).paint(dst,sky)
        # Integer translation: avoid a second interpolation pass.
        ox,oy=max(0,x),max(0,y)
        ex,ey=min(620,x+500),min(620,y+385)
        if ex>ox and ey>oy:
            stamp(dst[oy:ey,ox:ex],panel[oy-y:ey-y,ox-x:ex-x])


def impact_lines(dst,t,shift):
    u=(t-IMPACT)/.37
    if not 0<=u<=1:
        return
    for j in range(11):
        a=(j+.27)*2*pi/11
        r=22+57*u
        length=(13+6*(j%3))*(1-u)
        def ray(d):
            return point(431+shift[0]+d*cos(a),188+shift[1]+d*sin(a))
        cv2.line(dst,ray(r),ray(r+length),INK,5)
        cv2.line(dst,ray(r),ray(r+length),(255,223,106,255),3)

