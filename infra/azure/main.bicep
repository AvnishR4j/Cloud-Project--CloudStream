// CloudStream on Azure: Functions (Python) + Cosmos DB + Blob Storage (immutable archive) + Event Grid -> Queue
// + Communication Services email. Deployed by scripts/deploy_azure.sh into one resource group.
targetScope = 'resourceGroup'

@description('Short name used as a prefix for every resource (lowercase letters and digits).')
@minLength(3)
@maxLength(12)
param name string = 'cloudstream'

param location string = resourceGroup().location

@secure()
@description('Signs sign-in tokens. At least 32 random characters.')
param jwtSecret string

@description('Comma-separated emails that become teachers when they sign up.')
param teacherEmails string = ''

@description('off or gemini. Bedrock is AWS-only.')
@allowed(['off', 'gemini'])
param aiProvider string = 'off'

@secure()
param geminiApiKey string = ''

@secure()
param telegramBotToken string = ''

@secure()
param telegramWebhookSecret string = ''

param telegramBotUsername string = ''

@description('Only one Cosmos DB free-tier account is allowed per subscription. Set false if you already have one.')
param cosmosFreeTier bool = true

@description('Days the archived PDFs cannot be changed or deleted (an unlocked policy you can lock later).')
@minValue(1)
param archiveRetentionDays int = 1

@description('Where the Communication Services data lives (the resource itself is global).')
param emailDataLocation string = 'Asia Pacific'

param similarityFlagThreshold string = '0.9'
param similarityReviewThreshold string = '0.85'

var suffix = take(uniqueString(resourceGroup().id), 6)
var storageName = take('${name}${suffix}', 24)
var planName = '${name}-plan-${suffix}'
var appName = '${name}-api-${suffix}'
var cosmosName = '${name}-db-${suffix}'
var commName = '${name}-comm-${suffix}'
var emailName = '${name}-email-${suffix}'
var logName = '${name}-logs-${suffix}'
var insightsName = '${name}-ai-${suffix}'

// ------------------------------------------------------------------------------------------ monitoring
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logName
  location: location
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: insightsName
  location: location
  kind: 'web'
  properties: { Application_Type: 'web', WorkspaceResourceId: logs.id }
}

// ------------------------------------------------------------------------------------------ storage
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageName
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    // Browsers upload straight to the incoming container with a short-lived SAS URL, so it needs CORS.
    cors: {
      corsRules: [
        {
          allowedOrigins: ['*']
          allowedMethods: ['GET', 'PUT', 'HEAD', 'OPTIONS']
          allowedHeaders: ['*']
          exposedHeaders: ['*']
          maxAgeInSeconds: 600
        }
      ]
    }
  }
}

resource incoming 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'incoming'
}

resource archive 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'archive'
}

// The tamper-proof archive: once written, a PDF cannot be overwritten or deleted during the retention period.
resource archiveImmutability 'Microsoft.Storage/storageAccounts/blobServices/containers/immutabilityPolicies@2023-05-01' = {
  parent: archive
  name: 'default'
  properties: {
    immutabilityPeriodSinceCreationInDays: archiveRetentionDays
    allowProtectedAppendWrites: false
  }
}

resource artifacts 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'artifacts'
}

resource queueService 'Microsoft.Storage/storageAccounts/queueServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource blobEventsQueue 'Microsoft.Storage/storageAccounts/queueServices/queues@2023-05-01' = {
  parent: queueService
  name: 'blob-events'
}

resource pipelineQueue 'Microsoft.Storage/storageAccounts/queueServices/queues@2023-05-01' = {
  parent: queueService
  name: 'pipeline'
}

// Download bundles are temporary: delete them a day after they are made.
resource lifecycle 'Microsoft.Storage/storageAccounts/managementPolicies@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    policy: {
      rules: [
        {
          name: 'ExpireZipExports'
          enabled: true
          type: 'Lifecycle'
          definition: {
            filters: { blobTypes: ['blockBlob'], prefixMatch: ['artifacts/exports/'] }
            actions: { baseBlob: { delete: { daysAfterModificationGreaterThan: 1 } } }
          }
        }
      ]
    }
  }
}

// S3 -> SQS on AWS; Event Grid -> Storage Queue here. Every new file in `incoming` becomes one queue message.
resource blobTopic 'Microsoft.EventGrid/systemTopics@2022-06-15' = {
  name: '${name}-blob-topic-${suffix}'
  location: location
  properties: {
    source: storage.id
    topicType: 'Microsoft.Storage.StorageAccounts'
  }
}

resource blobSubscription 'Microsoft.EventGrid/systemTopics/eventSubscriptions@2022-06-15' = {
  parent: blobTopic
  name: 'incoming-to-queue'
  dependsOn: [queueService, blobEventsQueue]
  properties: {
    destination: {
      endpointType: 'StorageQueue'
      properties: { resourceId: storage.id, queueName: 'blob-events' }
    }
    filter: {
      includedEventTypes: ['Microsoft.Storage.BlobCreated']
      subjectBeginsWith: '/blobServices/default/containers/incoming/'
    }
    retryPolicy: { maxDeliveryAttempts: 10, eventTimeToLiveInMinutes: 1440 }
  }
}

// ------------------------------------------------------------------------------------------ Cosmos DB
resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-05-15' = {
  name: cosmosName
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    enableFreeTier: cosmosFreeTier
    // Strong consistency keeps the ledger's "latest entry" read honest across Function instances.
    consistencyPolicy: { defaultConsistencyLevel: 'Strong' }
    locations: [{ locationName: location, failoverPriority: 0, isZoneRedundant: false }]
    disableLocalAuth: false
    minimalTlsVersion: 'Tls12'
  }
}

resource cosmosDb 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-05-15' = {
  parent: cosmos
  name: 'cloudstream'
  properties: {
    resource: { id: 'cloudstream' }
    options: { throughput: 1000 } // shared by all containers; exactly the free-tier allowance
  }
}

var tables = ['Users', 'Classes', 'Members', 'Assignments', 'Submissions', 'Ledger', 'Insights']

resource cosmosContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for t in tables: {
  parent: cosmosDb
  name: t
  properties: {
    resource: {
      id: t
      partitionKey: { paths: ['/_pk'], kind: 'Hash' }
      indexingPolicy: { indexingMode: 'consistent', automatic: true, includedPaths: [{ path: '/*' }] }
    }
  }
}]

// ------------------------------------------------------------------------------------------ email
resource emailService 'Microsoft.Communication/emailServices@2023-04-01' = {
  name: emailName
  location: 'global'
  properties: { dataLocation: emailDataLocation }
}

resource emailDomain 'Microsoft.Communication/emailServices/domains@2023-04-01' = {
  parent: emailService
  name: 'AzureManagedDomain'
  location: 'global'
  properties: { domainManagement: 'AzureManaged' }
}

resource comm 'Microsoft.Communication/communicationServices@2023-04-01' = {
  name: commName
  location: 'global'
  properties: { dataLocation: emailDataLocation, linkedDomains: [emailDomain.id] }
}

// ------------------------------------------------------------------------------------------ Functions
resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: planName
  location: location
  sku: { name: 'Y1', tier: 'Dynamic' }
  kind: 'linux'
  properties: { reserved: true }
}

var storageConnection = 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}'
var siteUrl = storage.properties.primaryEndpoints.web

resource app 'Microsoft.Web/sites@2023-12-01' = {
  name: appName
  location: location
  kind: 'functionapp,linux'
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      cors: { allowedOrigins: [substring(siteUrl, 0, length(siteUrl) - 1)], supportCredentials: false }
      appSettings: [
        { name: 'FUNCTIONS_EXTENSION_VERSION', value: '~4' }
        { name: 'FUNCTIONS_WORKER_RUNTIME', value: 'python' }
        { name: 'AzureWebJobsStorage', value: storageConnection }
        { name: 'STORAGE_CONNECTION', value: storageConnection }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
        { name: 'ENABLE_ORYX_BUILD', value: 'true' }
        { name: 'CLOUD_PROVIDER', value: 'azure' }
        { name: 'COSMOS_CONNECTION_STRING', value: cosmos.listConnectionStrings().connectionStrings[0].connectionString }
        { name: 'COSMOS_DATABASE', value: 'cloudstream' }
        { name: 'INCOMING_BUCKET', value: 'incoming' }
        { name: 'ARCHIVE_BUCKET', value: 'archive' }
        { name: 'ARTIFACTS_BUCKET', value: 'artifacts' }
        { name: 'ACS_CONNECTION_STRING', value: comm.listKeys().primaryConnectionString }
        { name: 'SENDER_EMAIL', value: 'DoNotReply@${emailDomain.properties.fromSenderDomain}' }
        { name: 'APP_URL', value: siteUrl }
        { name: 'JWT_SECRET', value: jwtSecret }
        { name: 'TEACHER_EMAILS', value: teacherEmails }
        { name: 'AI_PROVIDER', value: aiProvider }
        { name: 'GEMINI_API_KEY', value: geminiApiKey }
        { name: 'TELEGRAM_BOT_TOKEN', value: telegramBotToken }
        { name: 'TELEGRAM_WEBHOOK_SECRET', value: telegramWebhookSecret }
        { name: 'TELEGRAM_BOT_USERNAME', value: telegramBotUsername }
        { name: 'SIM_FLAG_THRESHOLD', value: similarityFlagThreshold }
        { name: 'SIM_REVIEW_THRESHOLD', value: similarityReviewThreshold }
      ]
    }
  }
  dependsOn: [cosmosContainers]
}

output functionAppName string = app.name
output apiUrl string = 'https://${app.properties.defaultHostName}'
output siteUrl string = siteUrl
output storageAccountName string = storage.name
output cosmosAccountName string = cosmos.name
output senderEmail string = 'DoNotReply@${emailDomain.properties.fromSenderDomain}'
