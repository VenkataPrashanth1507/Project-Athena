package com.athena.android

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.layout.fillMaxSize

private val RootInk=Color(0xFF0B1020)
private val RootTeal=Color(0xFF45D6B5)
private val RootAmber=Color(0xFFFFC66D)

class MainActivity:ComponentActivity(){
 override fun onCreate(savedInstanceState:Bundle?){
  super.onCreate(savedInstanceState)
  window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
  setContent{
   MaterialTheme(colorScheme=darkColorScheme(primary=RootTeal,secondary=RootAmber,background=RootInk,surface=Color(0xFF151E32),onBackground=Color.White,onSurface=Color.White)){
    Surface(Modifier.fillMaxSize(),color=RootInk){AthenaRootApp(applicationContext)}
   }
  }
 }
}

@Composable
private fun AthenaRootApp(context:android.content.Context){
 var showLocalEngine by remember{mutableStateOf(false)}
 if(showLocalEngine) AthenaLocalApp(context){showLocalEngine=false}
 else AthenaOfflineDashboardApp(context,onOpenDataEngine={showLocalEngine=true})
}
