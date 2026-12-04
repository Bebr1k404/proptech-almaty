exec(open('train.py',encoding='utf-8').read())
import json
from sklearn.model_selection import cross_val_score, GridSearchCV, KFold
out={}
out['n']=len(df); out['ntr']=len(tr); out['nte']=len(te)
out['price']=dict(mean=float(df.price.mean()),med=float(df.price.median()),mn=float(df.price.min()),mx=float(df.price.max()))
out['ppm_mean']=float((df.price/df.area).mean())
out['area']=dict(mn=float(df.area.min()),mx=float(df.area.max()),mean=float(df.area.mean()))
kf=KFold(5,shuffle=True,random_state=42)
out['cv']={n:[float(np.mean(s)),float(np.std(s))] for n,s in {nm:cross_val_score(m.__class__(**m.get_params()),Xtr,ytr,cv=kf,scoring='r2') for nm,m in models.items()}.items()}
gs=GridSearchCV(GradientBoostingRegressor(learning_rate=.15,subsample=.8,random_state=42),{'n_estimators':[40,70,100],'max_depth':[2,3,4]},cv=3,scoring='r2').fit(Xtr,ytr)
out['grid']=[(p['max_depth'],p['n_estimators'],float(s)) for p,s in zip(gs.cv_results_['params'],gs.cv_results_['mean_test_score'])]
out['best']=gs.best_params_
p=np.exp(g.predict(Xte)); te2=te.copy(); te2['ape']=np.abs(p-yte)/yte*100; te2['ae']=np.abs(p-yte)
out['mape']=float(te2.ape.mean()); out['cover']=float(np.mean((np.log(yte)-g.predict(Xte)>=q[0])&(np.log(yte)-g.predict(Xte)<=q[1])))
out['dist']=te2.groupby('district').agg(n=('ape','size'),mape=('ape','mean'),mae=('ae','mean')).round(2).reset_index().values.tolist()
out['seg']={'new':float(te2[te2.age<=5].ape.mean()),'old':float(te2[te2.age>30].ape.mean())}
out['imp']=sorted(zip(['Район','Площадь','Комнаты','Этаж','Этажность','Возраст дома','Материал стен','Ремонт'],[float(v) for v in g.feature_importances_]),key=lambda z:-z[1])
out['q']=[float(v) for v in q]; out['trees']=len(trees); out['kb']=len(html)//1024
json.dump(out,open('stats.json','w'),ensure_ascii=False,indent=1); print(json.dumps(out,ensure_ascii=False,indent=1))
