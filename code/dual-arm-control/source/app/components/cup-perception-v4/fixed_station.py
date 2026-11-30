"""Fixed-workstation fallback, not a general cup detector or grasp estimator.

Every frame needs observed machine texture AND the reviewed cup's curved rim.
The search window excludes cups on the table. No last-result/identity fallback.
"""
import cv2
import numpy as np


def register_station(reference, gray, polygon):
    p = np.asarray(polygon, dtype=int)
    x1, y1 = p.min(axis=0)
    x2, y2 = p.max(axis=0)
    # Only the fixed central machine frame, not the dispenser/cup stack on
    # the left. Coordinates are for the reviewed 640x480 reference image.
    x1, y1 = max(x1,240), max(y1,170)
    x2, y2 = min(x2,365), min(y2,282)
    margin = 40
    h, w = gray.shape
    left, top = max(0, x1-margin), max(0, y1-margin)
    right, bottom = min(w, x2+margin), min(h, y2+margin)
    template = reference[y1:y2, x1:x2]
    search = gray[top:bottom, left:right]
    if min(template.shape) < 20 or np.std(template) < 15:
        return None
    scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, location = cv2.minMaxLoc(scores)
    # Reject another plausible station location, not nearby interpolation peaks.
    other = scores.copy()
    x, y = location
    other[max(0,y-8):y+9, max(0,x-8):x+9] = -1
    separation = float(score - other.max())
    if not np.isfinite(score) or score < .82 or separation < .06:
        return None
    matrix = np.float64([[1,0,left+x-x1], [0,1,top+y-y1]])
    # Validate separated halves; one surviving corner is not enough.
    patch = search[y:y+template.shape[0], x:x+template.shape[1]]
    for columns in np.array_split(np.arange(template.shape[1]), 2):
        a, b = template[:,columns].ravel(), patch[:,columns].ravel()
        if np.std(b) < 10 or np.corrcoef(a,b)[0,1] < .78:
            return None
    return matrix, float(score), separation


class RimMatcher:
    def __init__(self, reference, annotation):
        mask = np.zeros_like(reference)
        cv2.fillPoly(mask, [np.array(annotation['anchor_verification_polygon'],np.int32)], 255)
        ys, xs = np.where((cv2.Canny(reference,40,90)>0) & (mask>0))
        self.points = np.column_stack((xs,ys)).astype(float)
        gx = cv2.Sobel(reference,cv2.CV_32F,1,0)[ys,xs]
        gy = cv2.Sobel(reference,cv2.CV_32F,0,1)[ys,xs]
        norm = np.sqrt(gx*gx+gy*gy)+1e-6
        self.normals = np.column_stack((gx/norm,gy/norm))
        self.anchor = np.array(annotation['visible_lower_rim_anchor_uv'],float)
        self.annotation = annotation
        dx, dy = np.meshgrid(np.arange(-32,33), np.arange(-24,17))
        self.offsets = np.column_stack((dx.ravel(),dy.ravel()))
        self.variants = []
        for angle in [-8,-4,0,4,8]:
            for scale in [.85,.925,1,1.075,1.15]:
                matrix = cv2.getRotationMatrix2D(tuple(self.anchor),angle,scale)
                points = self.points @ matrix[:,:2].T + matrix[:,2]
                normals = self.normals @ (matrix[:,:2]/scale).T
                self.variants.append((matrix,points,normals))

    def match(self, aligned):
        if len(self.points) < 40:
            return {'detected':False,'reason':'insufficient_reference_rim_edges'}
        edge = cv2.Canny(aligned,40,90)
        distance = cv2.distanceTransform(255-edge,cv2.DIST_L2,3)
        gx = cv2.Sobel(aligned,cv2.CV_32F,1,0)
        gy = cv2.Sobel(aligned,cv2.CV_32F,0,1)
        magnitude = np.sqrt(gx*gx+gy*gy)+1e-6
        nx, ny = gx/magnitude, gy/magnitude
        candidates = []
        for matrix,points,normals in self.variants:
            xy = np.rint(points[None,:,:]+self.offsets[:,None,:]).astype(int)
            xx, yy = xy[:,:,0],xy[:,:,1]
            d = distance[yy,xx]
            orientation = np.maximum(nx[yy,xx]*normals[:,0]+ny[yy,xx]*normals[:,1],0)
            agreement = np.exp(-d*d/2)*orientation
            score = agreement.mean(axis=1)
            support = (d<=1.4).mean(axis=1)
            # All three sections must agree; a straight edge cannot replace a U rim.
            groups = [self.points[:,0]<164,
                      (self.points[:,0]>=164)&(self.points[:,0]<184),
                      self.points[:,0]>=184]
            sector = np.array([agreement[:,g].mean(axis=1) for g in groups]).min(axis=0)
            valid = (score>=.70)&(support>=.90)&(sector>=.55)
            for index in np.flatnonzero(valid):
                m = matrix.copy(); m[:,2] += self.offsets[index]
                candidates.append((float(score[index]),float(support[index]),
                                   float(sector[index]),m,self.offsets[index]))
        if not candidates:
            return {'detected':False,'reason':'curved_cup_rim_not_verified'}
        candidates.sort(key=lambda c:c[0],reverse=True)
        best = candidates[0]
        # A second, spatially separate rim in the outlet window is ambiguous.
        if any(np.linalg.norm(c[4]-best[4])>10 and c[0]>best[0]-.06 for c in candidates[1:]):
            return {'detected':False,'reason':'ambiguous_outlet_rims'}
        # Average equivalent fits to avoid quantized rotation/scale grid jitter.
        nearby = [c for c in candidates if c[0]>=best[0]-.035 and np.linalg.norm(c[4]-best[4])<=5]
        weights = np.exp([(c[0]-best[0])/.02 for c in nearby])
        matrix = np.average(np.array([c[3] for c in nearby]),axis=0,weights=weights)
        return {'detected':True,'reason':None,'rim_shape_score':best[0],
                'rim_edge_support':best[1],'rim_min_sector_score':best[2],
                'local_rim_affine':matrix.tolist(),
                'method':'fixed_station_observed_curved_rim',
                'semantic_identity_confirmed':True}
